// Point of Sale page additions (page_js in hooks.py; ERPNext's own files are untouched):
// 1. Walk-in details under the customer — Walk-in Name and Mobile, saved on the POS
//    Invoice (custom_walkin_name / custom_walkin_mobile, pos_walkin.py). Stores bill on
//    one fixed customer; these say who bought, and Recent Orders can search by them.
// 2. A loading indicator while the item list loads or searches.
// 3. Item search also by barcode (Item › Barcodes), see pos_brand_filter.get_items.
// 4. Checkout totals: "Balance to Pay" / "Change to Return" instead of ERPNext's
//    "Change Amount" showing the amount still owed.
// 5. Email Receipt from the store's own email account, with its default message
//    (POS Profile › Receipt Email), see pos_receipt_email.py.
// 6. Close the POS: the closing entry is built on the server and opens filled (pos_closing.py).
// 7. Open the POS: a user on only one POS Profile gets it filled in (pos_scope.my_pos_profiles), and
//    the cash opening is carried from the store's last closing (pos_cash.py).
(function () {
	const page = frappe.pages["point-of-sale"];
	if (!page || page.__dacs_extended) return;
	page.__dacs_extended = true;
	const original_on_page_load = page.on_page_load;

	page.on_page_load = function (wrapper) {
		// Patch the Point of Sale classes before the screen is built with them.
		frappe.require("point-of-sale.bundle.js", () => {
			dacs_patch_pos();
			original_on_page_load(wrapper);
			dacs_fit_height();
		});
	};

	function dacs_patch_pos() {
		const PS = erpnext.PointOfSale;
		if (!PS || PS.__dacs_patched) return;
		PS.__dacs_patched = true;
		dacs_style();

		// ---------------- walk-in details (ItemCart)
		const Cart = PS.ItemCart.prototype;
		const orig_init_customer = Cart.init_customer_selector;
		Cart.init_customer_selector = function () {
			orig_init_customer.apply(this, arguments);
			this.dacs_make_walkin();
		};

		Cart.dacs_make_walkin = function () {
			// One compact row, so the Item Cart keeps its height for the items.
			this.$customer_section.after(`<div class="dacs-walkin">
				<div class="dacs-walkin-title">${__("Walk-in")}</div>
				<div class="dacs-wn"></div><div class="dacs-wm"></div>
			</div>`);
			this.$walkin = this.$component.find(".dacs-walkin");
			const make = (sel, fieldname, label, placeholder, options) => frappe.ui.form.make_control({
				df: {
					fieldtype: "Data", fieldname, label, placeholder, options,
					onchange: () => this.dacs_set_walkin(fieldname),
				},
				parent: this.$walkin.find(sel),
				render_input: true,
			});
			this.walkin_name = make(".dacs-wn", "custom_walkin_name", __("Name"), __("Customer name"));
			this.walkin_mobile = make(".dacs-wm", "custom_walkin_mobile", __("Mobile No"), __("Mobile no"), "Phone");
		};

		Cart.dacs_set_walkin = function (fieldname) {
			const frm = this.events.get_frm();
			if (!frm || !frm.doc || frm.doc.docstatus !== 0) return;
			const ctrl = fieldname === "custom_walkin_name" ? this.walkin_name : this.walkin_mobile;
			let value = (ctrl.get_value() || "").trim();
			if (fieldname === "custom_walkin_mobile") value = value.replace(/[^\d+]/g, "");
			if ((frm.doc[fieldname] || "") !== value) frappe.model.set_value(frm.doctype, frm.docname, fieldname, value);
			if ((ctrl.get_value() || "") !== value) ctrl.set_value(value);  // show what is saved
		};

		Cart.dacs_refresh_walkin = function () {
			const frm = this.events.get_frm();
			if (!this.walkin_name || !frm || !frm.doc) return;
			const locked = frm.doc.docstatus !== 0;
			[["custom_walkin_name", this.walkin_name], ["custom_walkin_mobile", this.walkin_mobile]].forEach(([f, c]) => {
				c.set_value(frm.doc[f] || "");
				c.$input && c.$input.prop("readonly", locked);
			});
		};

		const orig_load_invoice = Cart.load_invoice;
		Cart.load_invoice = function () {
			const out = orig_load_invoice.apply(this, arguments);
			this.dacs_refresh_walkin();
			return out;
		};

		// ---------------- checkout totals (Payment): ERPNext shows the amount still to pay
		// under "Change Amount" (paid ₹1 of ₹199 read "Change Amount ₹198"). The third
		// box now says what it is: Balance to Pay (still owed), Change to Return (paid
		// more than the total, cash back) or Change Amount ₹0 (paid exactly).
		const Pay = PS.Payment.prototype;
		Pay.update_totals_section = function (doc) {
			if (!doc) doc = this.events.get_frm().doc;
			if (!this.$totals.is(":visible")) return;
			const currency = doc.currency;
			const grand_total = cint(frappe.sys_defaults.disable_rounded_total) ? doc.grand_total : doc.rounded_total || doc.grand_total;
			const paid = flt(doc.paid_amount);
			const remaining = flt(grand_total - paid, precision("grand_total", doc));
			let label, value, color;
			if (remaining > 0) { label = __("Balance to Pay"); value = remaining; color = "var(--orange-600, #c2410c)"; }
			else if (remaining < 0) { label = __("Change to Return"); value = -remaining; color = "var(--green-600, #15803d)"; }
			else { label = __("Change Amount"); value = 0; color = ""; }
			this.$totals.html(
				`<div class="col">
					<div class="total-label">${__("Grand Total")}</div>
					<div class="value">${format_currency(grand_total, currency)}</div>
				</div>
				<div class="seperator-y"></div>
				<div class="col">
					<div class="total-label">${__("Paid Amount")}</div>
					<div class="value">${format_currency(paid, currency)}</div>
				</div>
				<div class="seperator-y"></div>
				<div class="col dacs-balance">
					<div class="total-label" ${color ? `style="color:${color}"` : ""}>${label}</div>
					<div class="value" ${color ? `style="color:${color}"` : ""}>${format_currency(value, currency)}</div>
				</div>`
			);
		};

		// ---------------- Email Receipt (PastOrderSummary), pos_receipt_email.py: sent from
		// the store's own account (POS Profile › Receipt Email Account; refused without
		// one), the message box starts with POS Profile › Receipt Email Message, and the
		// customer gets a proper receipt mail with the invoice PDF.
		const Sum = PS.PastOrderSummary.prototype;
		const orig_init_email = Sum.init_email_print_dialog;
		Sum.init_email_print_dialog = function () {
			orig_init_email.call(this);
			const dlg = this.email_dialog, me = this;
			dlg.set_primary_action(__("Send"), () => me.send_email());
			const orig_show = dlg.show.bind(dlg);
			dlg.show = function () {
				const doc = me.doc || (me.events.get_frm() || {}).doc;
				dlg.set_value("content", "");
				dlg.$wrapper.find(".dacs-mail-warn").remove();
				orig_show();
				if (!doc || !doc.name) return;
				frappe.call({ method: "erp_dacsinc_custom.pos_receipt_email.get_receipt_defaults", args: { invoice: doc.name } })
					.then(({ message: d }) => {
						if (!d) return;
						if (d.message && !dlg.get_value("content")) dlg.set_value("content", d.message);
						if (d.last_email && !dlg.get_value("email_id")) dlg.set_value("email_id", d.last_email);
						if (!d.account_set) {
							$(`<div class="dacs-mail-warn alert alert-warning" style="margin:0 0 10px;font-size:var(--text-sm);">
								${__("No email account is set for this store. Ask an admin to choose one in POS Profile {0} › Receipt Email Account.", [frappe.utils.escape_html(d.pos_profile)])}
							</div>`).prependTo(dlg.$wrapper.find(".modal-body"));
						}
					});
			};
		};
		Sum.send_email = function () {
			const dlg = this.email_dialog, values = dlg.get_values();
			if (!values || dlg.__dacs_sending) return;
			const doc = this.doc || this.events.get_frm().doc;
			// One send per click: the button waits for the answer, and the box closes as soon
			// as the receipt is accepted (the mail itself goes out in the background).
			dlg.__dacs_sending = true;
			const btn = dlg.get_primary_btn().prop("disabled", true).text(__("Sending…"));
			const done = () => { dlg.__dacs_sending = false; btn.prop("disabled", false).text(__("Send")); };
			frappe.call({
				method: "erp_dacsinc_custom.pos_receipt_email.send_receipt",
				args: { invoice: doc.name, recipients: values.email_id, message: values.content || "" },
			}).then((r) => {
				done();
				if (!r || r.exc || !r.message) return;
				dlg.hide();
				frappe.show_alert({ message: __("Receipt is on its way to {0}.", [frappe.utils.escape_html(r.message.sent_to.join(", "))]), indicator: "green" });
				try { frappe.utils.play_sound("email"); } catch (e) { /* sound is optional */ }
			}, done);
		};

		// ---------------- Switch Store (POS menu): a user listed on several stores (POS Profile ›
		// Applicable for Users) moves to another of them without closing this shift. The same
		// store dialog: a store with an open shift is continued, otherwise its shift is opened.
		// The page then reloads into the chosen shift (pos_cash.get_shift).
		const SWITCH_KEY = "dacs_pos_switch_to";
		const dacs_switch_to = (opening) => {
			try { sessionStorage.setItem(SWITCH_KEY, opening); } catch (e) { /* reload still opens a shift */ }
			window.location.reload();
		};
		const orig_check = PS.Controller.prototype.check_opening_entry;
		PS.Controller.prototype.check_opening_entry = function () {
			let wanted = null;
			try { wanted = sessionStorage.getItem(SWITCH_KEY); sessionStorage.removeItem(SWITCH_KEY); } catch (e) { /* none */ }
			if (!wanted) return orig_check.call(this);
			frappe.call({ method: "erp_dacsinc_custom.pos_cash.get_shift", args: { name: wanted } }).then((r) => {
				if (r && r.message) this.prepare_app_defaults(r.message);
				else orig_check.call(this);
			}, () => orig_check.call(this));
		};
		const add_switch_menu = (ctrl) => {
			if (ctrl.__dacs_switch_menu) return;
			ctrl.__dacs_switch_menu = true;
			frappe.call({ method: "erp_dacsinc_custom.pos_scope.my_pos_profiles" }).then((r) => {
				if (((r && r.message) || []).length < 2) return;
				ctrl.page.add_menu_item(__("Switch Store"), () => {
					const go = () => { ctrl.__dacs_switching = true; ctrl.create_opening_voucher(); };
					const cart = ctrl.frm && ctrl.frm.doc && (ctrl.frm.doc.items || []).length;
					if (cart) frappe.confirm(__("The bill you are making will be dropped. Switch store?"), go);
					else go();
				});
			});
		};

		// ---------------- One shared shift per store (pos_cash.check_opening_entry / create_opening):
		// a store user continues the store's open shift, whoever opened it — say so.
		const orig_prepare = PS.Controller.prototype.prepare_app_defaults;
		PS.Controller.prototype.prepare_app_defaults = function (data) {
			if (data && data.user && data.user !== frappe.session.user) {
				frappe.show_alert({
					message: __("Continuing {0}'s shift, opened by {1} on {2}. Anyone at the store can close it.", [
						data.pos_profile, frappe.user.full_name(data.user),
						frappe.datetime.str_to_user(data.period_start_date)]),
					indicator: "blue",
				}, 10);
			}
			return orig_prepare.call(this, data);
		};
		// ERPNext rebuilds the POS menu (clear_menu) when the screen is made: add ours after it.
		const orig_menu = PS.Controller.prototype.prepare_menu;
		PS.Controller.prototype.prepare_menu = function () {
			const out = orig_menu.apply(this, arguments);
			this.__dacs_switch_menu = false;
			add_switch_menu(this);
			return out;
		};

		// ---------------- Open the POS (Controller): ERPNext's opening dialog, with the cash in
		// the drawer carried from the store's last closing (pos_cash.py):
		// - a user on only one POS Profile gets it filled in (pos_scope.my_pos_profiles);
		// - only cash is entered (card / UPI open at 0), pre-filled with what the last closing
		//   left in the drawer, which is shown above the table;
		// - a different cash amount asks for the reason (checked again on the server).
		PS.Controller.prototype.create_opening_voucher = function () {
			const me = this;
			let info = null;   // pos_cash.opening_defaults for the chosen store
			const money = (v) => format_currency(v, frappe.defaults.get_default("currency"));
			const cash_total = () => (dialog.fields_dict.balance_details.df.data || []).reduce((t, d) => t + flt(d.opening_amount), 0);
			const differs = () => !!(info && info.last) && Math.abs(cash_total() - flt(info.last.left)) > 0.004;
			const check = () => {
				const off = differs();
				dialog.set_df_property("reason", "hidden", !off);
				dialog.set_df_property("reason", "reqd", off);
				if (off) dialog.set_df_property("reason", "description",
					__("Opening with {0}, but {1} was left in the drawer at the last closing.", [money(cash_total()), money(info.last.left)]));
			};
			const load = async () => {
				const pos_profile = dialog.get_value("pos_profile");
				info = null;
				dialog.fields_dict.balance_details.df.data = [];
				dialog.fields_dict.balance_details.grid.refresh();
				dialog.fields_dict.carry.$wrapper.html("");
				check();
				if (!pos_profile) return;
				const r = await frappe.call({ method: "erp_dacsinc_custom.pos_cash.opening_defaults", args: { pos_profile } });
				if (dialog.get_value("pos_profile") !== pos_profile || !r || !r.message) return;
				info = r.message;
				// The store already has an open shift (one drawer, one shift): it is continued as it
				// is — no cash to enter, nothing new is created (pos_cash.create_opening).
				const open = info.open_shift;
				dialog.set_df_property("balance_details", "hidden", !!open);
				dialog.set_df_property("balance_details", "reqd", !open);
				dialog.set_primary_action(open ? __("Continue shift") : __("Submit"));
				if (open) {
					const e = frappe.utils.escape_html;
					dialog.fields_dict.carry.$wrapper.html(`<div class="dacs-carry">${__("{0} already has an open shift ({1}, opened by {2} on {3}).",
						[`<b>${e(pos_profile)}</b>`, e(open.name), e(open.user_name), e(open.opened)])}
						<div class="text-muted small">${__("You'll continue it: its opening cash stays as it was entered. Nothing new is created.")}</div></div>`);
					return;
				}
				const left = info.last ? flt(info.last.left) : 0;
				dialog.fields_dict.balance_details.df.data = info.cash.map((m, i) => ({ mode_of_payment: m, opening_amount: i === 0 ? left : 0 }));
				dialog.fields_dict.balance_details.grid.refresh();
				const esc = frappe.utils.escape_html;
				const l = info.last;
				dialog.fields_dict.carry.$wrapper.html(`<div class="dacs-carry">${l
					? `${__("Cash left in the drawer at the last closing")}: <b>${money(l.left)}</b>
						<div class="text-muted small">${esc(l.name)} · ${esc(l.period_end)} · ${esc(l.user_name || "")} ·
						${__("counted")} ${money(l.counted)} − ${__("handed over")} ${money(l.handed_over)}</div>`
					: __("No earlier closing for this store: enter the cash in the drawer now.")}
					${info.other.length ? `<div class="text-muted small">${esc(info.other.join(", "))}: ${__("start at 0")}</div>` : ""}</div>`);
				check();
			};
			const dialog = new frappe.ui.Dialog({
				title: me.__dacs_switching ? __("Switch Store") : __("Create POS Opening Entry"),
				static: !me.__dacs_switching,  // switching can be cancelled; the first opening can't
				on_hide: () => { me.__dacs_switching = false; },
				fields: [
					{ fieldtype: "Link", label: __("Company"), default: frappe.defaults.get_default("company"), options: "Company",
					  fieldname: "company", reqd: 1 },
					{ fieldtype: "Link", label: __("POS Profile"), options: "POS Profile", fieldname: "pos_profile", reqd: 1,
					  // the stores this user is listed on (POS Profile › Applicable for Users) — for admins too
					  get_query: () => ({ query: "erpnext.accounts.doctype.pos_profile.pos_profile.pos_profile_query",
						  filters: { company: dialog.get_value("company") } }),
					  onchange: () => load() },
					{ fieldtype: "HTML", fieldname: "carry" },
					{ fieldname: "balance_details", fieldtype: "Table", label: __("Cash in the drawer now"), cannot_add_rows: true,
					  cannot_delete_rows: true, in_place_edit: true, reqd: 1, data: [],
					  fields: [
						{ fieldname: "mode_of_payment", fieldtype: "Link", in_list_view: 1, label: __("Mode of Payment"),
						  options: "Mode of Payment", reqd: 1, read_only: 1 },
						{ fieldname: "opening_amount", fieldtype: "Currency", in_list_view: 1, label: __("Opening Amount"),
						  options: "company:company_currency",
						  onchange: function () {
							dialog.fields_dict.balance_details.df.data.some((d) => {
								if (d.idx == this.doc.idx) { d.opening_amount = this.value; return true; }
							});
							check();
						  } },
					  ] },
					{ fieldtype: "Data", fieldname: "reason", label: __("Reason the cash differs"), hidden: 1 },
				],
				primary_action: async function ({ company, pos_profile, reason }) {
					if (!info) return;
					const switching = me.__dacs_switching;  // read before hide() resets it
					if (info.open_shift) {
						const res = await frappe.call({
							method: "erp_dacsinc_custom.pos_cash.create_opening",
							args: { pos_profile, company, balance_details: [] },  // continues the open shift
							freeze: true,
						});
						if (res.exc || !res.message) return;
						dialog.hide();
						if (switching) return dacs_switch_to(res.message.name);
						me.prepare_app_defaults(res.message);
						return;
					}
					const cash = (dialog.fields_dict.balance_details.df.data || []).map((d) => ({ mode_of_payment: d.mode_of_payment, opening_amount: flt(d.opening_amount) }));
					if (differs() && !(reason || "").trim()) {
						frappe.msgprint(__("Give the reason the cash differs from the last closing."));
						return;
					}
					const balance_details = cash.concat(info.other.map((m) => ({ mode_of_payment: m, opening_amount: 0 })));
					if (!balance_details.length) {
						frappe.msgprint(__("This POS Profile has no payment methods."));
						return;
					}
					const res = await frappe.call({
						method: "erp_dacsinc_custom.pos_cash.create_opening",
						args: { pos_profile, company, balance_details, reason: differs() ? reason : "" },
						freeze: true,
					});
					if (res.exc || !res.message) return;
					dialog.hide();
					if (switching) return dacs_switch_to(res.message.name);
					me.prepare_app_defaults(res.message);
				},
				primary_action_label: __("Submit"),
				// a way out without opening a shift (the first opening can't be dismissed otherwise)
				secondary_action_label: __("Back"),
				secondary_action: () => {
					dialog.hide();
					if (me.__dacs_switching) return;
					if (window.history.length > 1) window.history.back();
					else frappe.set_route("pos");
				},
			});
			// leaving the POS page by any route closes it, so it never stays over another page
			frappe.router.on("change", () => {
				if (dialog.display && frappe.get_route()[0] !== "point-of-sale") dialog.hide();
			});
			dialog.show();
			// only the store's cash rows: no adding, uploading or removing rows
			dialog.$wrapper.addClass("dacs-opening");
			frappe.call({
				method: "erp_dacsinc_custom.pos_scope.my_pos_profiles",
				args: { company: dialog.get_value("company") },
			}).then((r) => {
				const mine = (r && r.message) || [];
				if (mine.length === 1 && !dialog.get_value("pos_profile")) dialog.set_value("pos_profile", mine[0]);
			});
		};

		// ---------------- Close the POS (Controller): the closing entry is built on the
		// server in one call (pos_closing.make_closing_entry: bills, payments, taxes,
		// totals) and opens already filled. ERPNext opened it empty and loaded it in the
		// browser, where two loads could run at once and wipe each other (slow, wrong).
		PS.Controller.prototype.close_pos = function () {
			if (!this.$components_wrapper.is(":visible")) return;
			frappe.call({
				method: "erp_dacsinc_custom.pos_closing.make_closing_entry",
				args: { pos_opening_entry: this.pos_opening },
				freeze: true, freeze_message: __("Preparing the closing entry…"),
			}).then((r) => {
				if (!r || !r.message) return;
				const doc = frappe.model.sync(r.message)[0];
				frappe.set_route("Form", "POS Closing Entry", doc.name);
			});
		};

		// ---------------- loading indicator (ItemSelector)
		const Sel = PS.ItemSelector.prototype;
		const orig_get_items = Sel.get_items;
		Sel.get_items = function () {
			this.dacs_loading(true);
			const call = orig_get_items.apply(this, arguments);
			const done = () => this.dacs_loading(false);
			if (call && call.always) call.always(done);
			else if (call && call.finally) call.finally(done);
			else done();
			return call;
		};

		const orig_render = Sel.render_item_list;
		Sel.render_item_list = function (items) {
			const out = orig_render.apply(this, arguments);
			this.dacs_loading(false);
			if (!items || !items.length) {
				this.$items_container && this.$items_container.html(
					`<div class="dacs-pos-empty">${__("No items found")}</div>`);
			}
			return out;
		};

		// "MRP (incl. tax)" column in the item list (list view only). The server
		// (pos_brand_filter.get_items) puts mrp_incl_tax = POS Price + the item's GST on each
		// item; here it is shown as a column, between Price and UOM. Added from the app, not core.
		const orig_header = Sel.render_item_list_column_header;
		Sel.render_item_list_column_header = function () {
			const $h = $(orig_header.apply(this, arguments));
			if (!$h.find(".column-mrp").length) {
				$h.find(".column-price").after(`<div class="column-mrp">${__("MRP (incl. tax)")}</div>`);
			}
			return $h;
		};
		const orig_item_html = Sel.get_item_html;
		Sel.get_item_html = function (item) {
			const html = orig_item_html.apply(this, arguments);
			const mrp = flt(item && item.mrp_incl_tax);
			if (mrp <= 0) return html;   // no MRP to show — leave the item as core rendered it
			const txt = format_currency(mrp, item && item.currency, flt(mrp, 2) % 1 != 0 ? 2 : 0);
			const $el = $(html);
			if (this.hide_images) {
				// list view: the MRP as a column, between Price and UOM
				$el.find(".item-detail > .item-price").after(`<div class="item-mrp">${txt}</div>`);
			} else {
				// card view: the MRP as a small line under the rate
				$el.find(".item-detail > .item-rate").after(`<div class="item-mrp-card">${__("MRP")} ${txt}</div>`);
			}
			return $el;
		};

		// Item search. Only the first 500 items (alphabetical) are loaded into the screen, so a
		// search there alone misses everything after them. Matches among the loaded items show at
		// once; the server (pos_brand_filter.get_conditions: every word in code, name, barcode,
		// brand, item group, description) then adds the rest. An exact barcode (a scan) shows
		// just that item, so auto-add still works.
		Sel.filter_items = function ({ search_term = "" } = {}) {
			const term = search_term.toLowerCase().trim();
			const seq = (this.__dacs_search_seq = (this.__dacs_search_seq || 0) + 1);
			if (!term) {
				this.items = this.all_items || [];
				this.render_item_list(this.items);
				return;
			}
			const tokens = term.split(/\s+/).filter(Boolean);
			let local = [];
			if (this.all_items) {
				const exact = this.all_items.filter(it => (it.barcodes || []).concat(it.barcode || [])
					.some(b => String(b).toLowerCase() === term));
				if (exact.length) {
					this.items = exact;
					this.render_item_list(exact);
					this.perform_auto_add_logic && this.perform_auto_add_logic();
					return;
				}
				const scored = this.all_items.reduce((acc, item) => {
					const codes = (item.barcodes || []).concat(item.barcode || []).join(" ");
					const pool = `${item.item_code} ${item.item_name} ${codes} ${item.description || ""}`.toLowerCase();
					if (tokens.every(t => pool.includes(t))) {
						let score = 0;
						const code = item.item_code.toLowerCase();
						if (code === term) score += 2000;
						else if (code.startsWith(term)) score += 1000;
						if (item.item_name.toLowerCase().includes(term)) score += 500;
						if (codes.toLowerCase().includes(term)) score += 300;
						acc.push({ item, score });
					}
					return acc;
				}, []);
				scored.sort((a, b) => b.score - a.score);
				local = scored.map(s => s.item);
				if (local.length) {
					this.items = local;
					this.render_item_list(local);
				}
			}
			this.get_items({ search_term: term, page_length: 100 }).then(({ message }) => {
				if (seq !== this.__dacs_search_seq) return;  // a newer search is running
				const seen = new Set(local.map(i => i.item_code));
				const merged = local.concat(((message && message.items) || []).filter(i => !seen.has(i.item_code)));
				this.items = merged;
				this.render_item_list(merged);
				this.perform_auto_add_logic && this.perform_auto_add_logic();
			});
		};

		Sel.dacs_loading = function (on) {
			const $c = this.$items_container;
			if (!$c) return;
			this.__dacs_pending = Math.max(0, (this.__dacs_pending || 0) + (on ? 1 : -1));
			$c.parent().find(".dacs-pos-loading").remove();
			if (this.__dacs_pending > 0) {
				$c.before(`<div class="dacs-pos-loading"><span class="dacs-spinner"></span>${__("Loading items…")}</div>`);
			}
		};
	}

	// Every Point of Sale column is exactly as tall as the space left below the header
	// (whatever the screen, and again when a banner is closed or the window resized),
	// so nothing is pushed off the bottom; each part scrolls inside itself instead.
	function dacs_fit_height() {
		const fit = () => {
			const app = document.querySelector(".point-of-sale-app");
			if (!app || !app.offsetParent) return;
			const top = app.getBoundingClientRect().top + window.scrollY;
			const h = Math.max(420, Math.floor(window.innerHeight - top - 12));
			document.documentElement.style.setProperty("--dacs-pos-h", h + "px");
		};
		fit();
		window.addEventListener("resize", fit);
		if (window.ResizeObserver) new ResizeObserver(fit).observe(document.body);
		setTimeout(fit, 800);
		setTimeout(fit, 2500);
	}

	function dacs_style() {
		if (document.getElementById("dacs-pos-style")) return;
		const css = document.createElement("style");
		css.id = "dacs-pos-style";
		css.textContent = `
			/* list view (items-container.hide-item-image): one 5-column grid shared by the header row and
			   every item row, so columns line up exactly and never overflow (minmax(0, …fr) fits the width). */
			.point-of-sale-app .items-container.hide-item-image > .list-column,
			.point-of-sale-app .items-container.hide-item-image > .item-wrapper > .item-detail {
				display: grid !important;
				grid-template-columns: minmax(0, 2.4fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr) !important;
				gap: 0.75rem !important; align-items: center !important; width: 100% !important; }
			.point-of-sale-app .items-container.hide-item-image > .list-column > div,
			.point-of-sale-app .items-container.hide-item-image > .item-wrapper > .item-detail > div {
				width: auto !important; min-width: 0 !important; text-align: left !important; }
			.point-of-sale-app .items-container.hide-item-image > .list-column > .column-qty-available,
			.point-of-sale-app .items-container.hide-item-image > .item-wrapper > .item-detail > .item-qty-available {
				text-align: right !important; justify-self: end !important; }
			.point-of-sale-app .items-container.hide-item-image > .item-wrapper > .item-detail > .item-mrp {
				font-weight: 600; color: #1a7f37; }
			/* card/grid view: the MRP as a small line under the rate; let the box grow so it isn't clipped */
			.point-of-sale-app .item-wrapper > .item-detail:has(> .item-mrp-card) {
				height: auto !important; min-height: 4.6rem !important; padding-bottom: 4px; }
			.point-of-sale-app .item-wrapper > .item-detail > .item-mrp-card {
				font-size: 12px; font-weight: 600; color: #1a7f37; margin-top: 2px; line-height: 1.2; }
			/* opening dialog: what the last closing left in the drawer */
			.dacs-carry { padding: 10px 12px; border-radius: var(--border-radius-md, 8px); background: var(--subtle-fg, #f4f5f6);
				font-size: var(--text-sm, 13px); line-height: 1.5; margin-bottom: 4px; }
			.dacs-carry .small { font-size: 12px; }
			.dacs-opening .grid-add-row, .dacs-opening .grid-add-multiple-rows, .dacs-opening .grid-upload,
			.dacs-opening .grid-remove-rows, .dacs-opening .grid-remove-all-rows, .dacs-opening .grid-footer { display: none !important; }
			/* same card as the customer / cart cards (.pos-card), kept to one row */
			.point-of-sale-app .customer-cart-container > .dacs-walkin { background-color: var(--fg-color);
				box-shadow: var(--shadow-base); border-radius: var(--border-radius-md); flex-shrink: 0;
				padding: var(--padding-sm) var(--padding-lg); margin-top: var(--margin-sm);
				display: grid; grid-template-columns: auto minmax(0, 1fr) minmax(0, 1fr); gap: var(--margin-sm); align-items: center; }
			.point-of-sale-app .dacs-walkin-title { font-weight: 600; font-size: var(--text-sm); color: var(--text-muted); white-space: nowrap; }
			.point-of-sale-app .dacs-walkin .frappe-control, .point-of-sale-app .dacs-walkin .form-group { margin: 0; }
			.point-of-sale-app .dacs-walkin .control-label, .point-of-sale-app .dacs-walkin .help-box { display: none; }
			.point-of-sale-app .dacs-walkin input { height: 30px; font-size: var(--text-sm); }
			.point-of-sale-app .customer-cart-container > .dacs-walkin + .cart-container { margin-top: var(--margin-sm); }
			@media (max-width: 1199px) {
				.point-of-sale-app .customer-cart-container > .dacs-walkin { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
				.point-of-sale-app .dacs-walkin-title { grid-column: 1 / -1; }
			}
			.point-of-sale-app .dacs-pos-loading { display: flex; align-items: center; justify-content: center; gap: 10px;
				padding: 24px; color: var(--text-muted); font-size: var(--text-md); }
			.point-of-sale-app .dacs-spinner { width: 20px; height: 20px; border-radius: 50%; border: 3px solid var(--gray-300);
				border-top-color: var(--primary); animation: dacs-spin .8s linear infinite; }
			.point-of-sale-app .dacs-pos-empty { padding: 32px; text-align: center; color: var(--text-muted); width: 100%; grid-column: 1 / -1; }
			@keyframes dacs-spin { to { transform: rotate(360deg); } }

			/* ================= layout =================
			   Columns are exactly as tall as the space below the header (--dacs-pos-h,
			   dacs_fit_height); each part scrolls inside itself, so nothing is cut off. */
			.point-of-sale-app { padding-top: 2px; padding-bottom: 0; }
			.point-of-sale-app > section { height: var(--dacs-pos-h, calc(100vh - 12rem)) !important; min-height: 440px !important; }

			/* --- cart column: customer + walk-in keep their size, the cart gets the rest */
			.point-of-sale-app > .customer-cart-container { overflow: hidden; padding: 2px 3px 3px; }
			.point-of-sale-app > .customer-cart-container > .customer-section { flex-shrink: 0; padding: var(--padding-sm) var(--padding-lg) !important; }
			.point-of-sale-app > .customer-cart-container > .cart-container { height: auto !important; flex: 1 1 0; min-height: 0;
				margin-top: var(--margin-sm) !important; }
			.point-of-sale-app .abs-cart-container { padding: var(--padding-sm) var(--padding-lg) var(--padding-md) !important; }
			.point-of-sale-app .abs-cart-container > .cart-label { padding-bottom: var(--padding-xs) !important; }
			.point-of-sale-app .abs-cart-container > .cart-header { padding-bottom: var(--padding-xs) !important; font-size: var(--text-sm) !important; }
			.point-of-sale-app .abs-cart-container > .cart-items-section { flex: 1 1 0 !important; min-height: 120px; overflow-y: auto !important; }
			.point-of-sale-app .abs-cart-container > .cart-totals-section { flex-shrink: 0; padding-top: var(--padding-xs) !important; }
			.point-of-sale-app .cart-totals-section > .add-discount-wrapper { padding: 5px var(--padding-sm) !important; margin-bottom: 4px !important; }
			.point-of-sale-app .cart-totals-section > .item-qty-total-container,
			.point-of-sale-app .cart-totals-section > .net-total-container { padding: 2px 0 !important; font-size: var(--text-sm) !important; }
			.point-of-sale-app .cart-totals-section > .taxes-container { padding: 0 !important; }
			.point-of-sale-app .cart-totals-section .tax-row { padding: 1px 0 !important; font-size: var(--text-sm) !important; line-height: 1.5 !important; }
			.point-of-sale-app .cart-totals-section > .grand-total-container { padding: 4px 0 !important; }
			.point-of-sale-app .cart-totals-section > .checkout-btn,
			.point-of-sale-app .cart-totals-section > .edit-cart-btn { padding: 8px !important; margin-top: 6px !important; }

			/* --- checkout: modes, then fields + number pad (flexes), then totals + button */
			.point-of-sale-app > .payment-container { overflow: hidden !important; min-height: 0; }
			.point-of-sale-app > .payment-container > .section-label { margin-bottom: var(--margin-sm) !important; flex-shrink: 0; }
			.point-of-sale-app > .payment-container > .payment-modes { flex-shrink: 0; }
			.point-of-sale-app > .payment-container > .fields-numpad-container { height: auto !important; flex: 1 1 0 !important; min-height: 0 !important; overflow: hidden; }
			.point-of-sale-app > .payment-container > .fields-numpad-container > .fields-section { height: auto !important; min-height: 0; overflow: hidden; }
			.point-of-sale-app > .payment-container .invoice-fields { height: auto !important; flex: 1 1 0; min-height: 0; overflow-y: auto !important; }
			.point-of-sale-app > .payment-container > .fields-numpad-container > .number-pad { min-height: 0; overflow: hidden; }
			.point-of-sale-app > .payment-container .numpad-btn { height: auto !important; min-height: 38px; }
			.point-of-sale-app > .payment-container > .totals-section { flex-shrink: 0; }
			.point-of-sale-app > .payment-container > .submit-order-btn { flex-shrink: 0; position: static; }

			/* --- item edit mode (a cart item clicked): compact number pad in the cart, Item Details scrolls */
			.point-of-sale-app .abs-cart-container > .numpad-section { flex-shrink: 0; margin-top: 4px !important; padding: 4px var(--padding-xs) 0 !important; }
			.point-of-sale-app .numpad-section > .numpad-totals { margin-bottom: 6px !important; font-size: var(--text-sm) !important; }
			.point-of-sale-app .numpad-section > .numpad-container { gap: 6px !important; margin-bottom: 6px !important; }
			.point-of-sale-app .numpad-section > .numpad-container > .numpad-btn { padding: 4px !important; min-height: 34px; }
			.point-of-sale-app .numpad-section > .checkout-btn { padding: 8px !important; margin-bottom: 4px !important; }
			.point-of-sale-app > .item-details-container { overflow-y: auto !important; }
			.point-of-sale-app > .item-details-container > * { flex-shrink: 0; }

			/* --- recent orders + order summary: scroll inside, buttons stay at the bottom */
			.point-of-sale-app > .past-order-list > .invoices-container { overflow-y: auto !important; min-height: 0; }
			.point-of-sale-app > .past-order-summary { overflow: hidden; }
			.point-of-sale-app > .past-order-summary .abs-container { overflow-y: auto !important; }
			/* cards keep their full height (no squeeze-and-overlap); the whole summary scrolls */
			.point-of-sale-app > .past-order-summary .abs-container > * { flex-shrink: 0 !important; }
			.point-of-sale-app > .past-order-summary .summary-btns { position: static; padding: var(--padding-sm) 0; }
			/* order summary: full item names (wrap, never cut with "…"), qty and amount beside them */
			.point-of-sale-app > .past-order-summary .item-row-wrapper { align-items: flex-start !important; gap: var(--margin-sm); }
			.point-of-sale-app > .past-order-summary .item-row-wrapper > .item-name { white-space: normal !important; overflow: visible !important;
				text-overflow: clip !important; overflow-wrap: anywhere; line-height: 1.35; }
			.point-of-sale-app > .past-order-summary .item-row-wrapper > .item-qty,
			.point-of-sale-app > .past-order-summary .item-row-wrapper > .item-rate-disc { white-space: nowrap; flex-shrink: 0; }
			/* "Additional Information" only when the POS Profile adds fields to it */
			.point-of-sale-app > .payment-container .fields-section:has(.invoice-fields:empty) { display: none !important; }

			/* --- shorter screens (laptops): compact, so at least 5 cart items show */
			@media (max-height: 820px) {
				.point-of-sale-app .customer-display .customer-image { width: 2.25rem !important; height: 2.25rem !important; margin-right: var(--margin-sm) !important; }
				.point-of-sale-app .customer-display .customer-abbr { font-size: var(--text-lg) !important; }
				.point-of-sale-app .customer-display .customer-name { font-size: var(--text-md) !important; }
				.point-of-sale-app .customer-display .customer-desc { font-size: var(--text-xs) !important; }
				.point-of-sale-app .abs-cart-container > .cart-label { display: none !important; }
				.point-of-sale-app .abs-cart-container { padding-top: var(--padding-sm) !important; }
				.point-of-sale-app .abs-cart-container > .cart-items-section { min-height: 170px; }
				.point-of-sale-app .cart-items-section > .cart-item-wrapper { padding: 3px var(--padding-sm) !important; }
				.point-of-sale-app .cart-item-wrapper > .item-image { width: 1.6rem !important; height: 1.6rem !important; margin-right: var(--margin-sm) !important; }
				.point-of-sale-app .cart-item-wrapper > .item-image .item-abbr { font-size: var(--text-sm) !important; }
				.point-of-sale-app .cart-item-wrapper .item-name { font-size: var(--text-sm) !important; }
				.point-of-sale-app .cart-item-wrapper .item-desc { display: none !important; }
				/* item edit mode: pad buttons slimmer; totals line + Checkout share one row under the pad */
				.point-of-sale-app .abs-cart-container > .numpad-section[style*="flex"] { display: grid !important; grid-template-columns: minmax(0, 1fr) auto; column-gap: var(--margin-sm); align-items: center; }
				.point-of-sale-app .numpad-section > .numpad-container { grid-column: 1 / -1; grid-row: 1; }
				.point-of-sale-app .numpad-section > .numpad-totals { grid-row: 2; margin: 0 0 4px !important; font-size: var(--text-xs) !important; gap: var(--margin-sm); flex-wrap: wrap; }
				.point-of-sale-app .numpad-section > .checkout-btn { grid-row: 2; padding: 6px var(--padding-lg) !important; }
				.point-of-sale-app .numpad-section > .numpad-container { gap: 4px !important; margin-bottom: 4px !important; }
				.point-of-sale-app .numpad-section > .numpad-container > .numpad-btn { min-height: 26px; height: 26px; padding: 0 2px !important; }
				.point-of-sale-app .numpad-totals > .numpad-item-qty-total, .point-of-sale-app .numpad-totals > .numpad-net-total { display: none; }
				.point-of-sale-app .numpad-totals > .numpad-grand-total { font-size: var(--text-md); }
				.point-of-sale-app .cart-item-wrapper .item-amount, .point-of-sale-app .cart-item-wrapper .item-qty { font-size: var(--text-sm) !important; }
				/* the ":not" keeps ERPNext's inline display:none (item edit mode shows the number pad instead) */
				.point-of-sale-app .abs-cart-container > .cart-totals-section:not([style*="none"]) { display: grid !important; grid-template-columns: 1fr 1fr; column-gap: var(--margin-lg); }
				.point-of-sale-app .cart-totals-section > .add-discount-wrapper,
				.point-of-sale-app .cart-totals-section > .grand-total-container,
				.point-of-sale-app .cart-totals-section > .checkout-btn,
				.point-of-sale-app .cart-totals-section > .edit-cart-btn,
				.point-of-sale-app .cart-totals-section > .taxes-container { grid-column: 1 / -1; }
				.point-of-sale-app .cart-totals-section > .taxes-container { display: grid !important; grid-template-columns: 1fr 1fr; column-gap: var(--margin-lg); }
				.point-of-sale-app .cart-totals-section > .taxes-container:empty { display: none !important; }
				.point-of-sale-app .cart-totals-section > .grand-total-container { font-size: var(--text-lg) !important; }
				/* checkout */
				.point-of-sale-app > .payment-container { padding: var(--padding-md) var(--padding-lg) !important; }
				.point-of-sale-app > .payment-container .mode-of-payment { padding: var(--padding-sm) var(--padding-md) !important; }
				.point-of-sale-app > .payment-container .numpad-container { gap: 6px !important; row-gap: 6px !important; }
				.point-of-sale-app > .payment-container .numpad-btn { min-height: 30px; padding: 2px 4px !important; margin: 0 !important; }
				.point-of-sale-app > .payment-container .payment-modes { margin-bottom: 4px !important; padding-bottom: 4px !important; }
				.point-of-sale-app > .payment-container .fields-section .section-label { margin-bottom: 4px !important; }
				.point-of-sale-app > .payment-container > .totals-section { margin: var(--margin-sm) 0 !important; }
				.point-of-sale-app > .payment-container > .totals-section .totals { padding: var(--padding-sm) !important; }
				.point-of-sale-app > .payment-container > .totals-section .value { font-size: var(--text-xl) !important; }
			}

			/* --- payment modes: a wrapping grid, never a sideways-scrolling row; every mode is
			   visible, the amount stays inside its card, and the selected mode takes a full row
			   for its amount box and cash shortcuts */
			.point-of-sale-app > .payment-container > .payment-modes { display: grid !important;
				grid-template-columns: repeat(auto-fill, minmax(min(100%, 210px), 1fr)); gap: var(--margin-sm);
				overflow-x: hidden !important; overflow-y: auto !important; max-height: 46%; align-items: start;
				padding: 2px 2px var(--padding-sm) !important; margin-bottom: var(--margin-sm) !important; }
			.point-of-sale-app > .payment-container .payment-mode-wrapper { min-width: 0 !important; max-width: none !important; padding: 0 !important; }
			.point-of-sale-app > .payment-container .payment-mode-wrapper:has(> .mode-of-payment.border-primary) { grid-column: 1 / -1; }
			.point-of-sale-app > .payment-container .mode-of-payment { display: flex; flex-wrap: wrap; align-items: center;
				column-gap: var(--margin-sm); row-gap: 6px; min-height: 46px; width: 100%; margin: 0 !important; line-height: 1.3; }
			.point-of-sale-app > .payment-container .mode-of-payment > .pay-amount,
			.point-of-sale-app > .payment-container .mode-of-payment > .loyalty-amount-name { float: none !important; margin-left: auto; white-space: nowrap; }
			.point-of-sale-app > .payment-container .mode-of-payment > .mode-of-payment-control,
			.point-of-sale-app > .payment-container .mode-of-payment > .cash-shortcuts { flex: 1 1 100%; margin: 0 !important; }
			.point-of-sale-app > .payment-container .mode-of-payment > .mode-of-payment-control .form-group { margin-bottom: 0; }
			/* number pad: a proper keypad at the right, next to the totals */
			.point-of-sale-app > .payment-container > .fields-numpad-container > .number-pad { flex: 0 0 auto !important;
				width: min(340px, 100%); max-width: none !important; margin-left: auto; }
			.point-of-sale-app > .payment-container .number-pad .numpad-container { width: 100%; gap: 8px !important; margin-bottom: var(--margin-sm) !important; }
			.point-of-sale-app > .payment-container .number-pad .numpad-btn { min-height: 44px; font-size: var(--text-lg); font-weight: 500; }
			@media (max-height: 820px) {
				.point-of-sale-app > .payment-container .number-pad .numpad-btn { min-height: 36px; font-size: var(--text-md); }
				.point-of-sale-app > .items-selector .item-wrapper .item-display { height: 6.5rem !important; min-height: 6.5rem !important; }
			}

			/* --- tablets: items on top, cart below; the page scrolls normally */
			@media (max-width: 991px) {
				/* doubled class: beats ERPNext's own "!important" column spans */
				.point-of-sale-app.point-of-sale-app { grid-template-columns: minmax(0, 1fr) !important; }
				.point-of-sale-app.point-of-sale-app > section { grid-column: 1 / -1 !important; }
				.point-of-sale-app > .items-selector, .point-of-sale-app > .past-order-list { height: 60vh !important; min-height: 380px !important; }
				.point-of-sale-app > .customer-cart-container, .point-of-sale-app > .payment-container,
				.point-of-sale-app > .past-order-summary, .point-of-sale-app > .item-details-container { height: auto !important; min-height: 0 !important; }
				/* the cart card grows with its content (checkout totals + Edit Cart are never cut) */
				.point-of-sale-app > .customer-cart-container > .cart-container { flex: none; min-height: 0; }
				.point-of-sale-app .cart-container > .abs-cart-container { position: static !important; height: auto !important; }
				.point-of-sale-app .abs-cart-container > .cart-items-section { min-height: 290px !important; }
				.point-of-sale-app > .payment-container > .fields-numpad-container { flex: none !important; }
				.point-of-sale-app > .payment-container .invoice-fields { max-height: 220px; flex: none; }
				.point-of-sale-app > .past-order-summary .abs-container { position: static !important; }
				/* smaller item cards: 3-4 per row instead of 2 big ones */
				.point-of-sale-app > .items-selector > .items-container { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)) !important; }
				.point-of-sale-app > .items-selector .item-wrapper .item-display { height: 5.5rem !important; min-height: 5.5rem !important; }
			}
			/* --- phones: one payment mode per row, smaller amounts */
			@media (max-width: 620px) {
				/* page title in full ("Point of Sale"), the store name below it if needed */
				[data-page-route="point-of-sale"] .page-head .title-text { max-width: none !important; overflow: visible !important; white-space: nowrap; }
				[data-page-route="point-of-sale"] .page-head .page-title { flex-wrap: wrap; row-gap: 2px; }
				/* item search: heading on its own row, then search and group side by side at full width */
				.point-of-sale-app > .items-selector > .filter-section { padding: var(--padding-md) !important; row-gap: 6px; }
				.point-of-sale-app > .items-selector > .filter-section > .label { grid-column: 1 / -1 !important; }
				.point-of-sale-app > .items-selector > .filter-section > .search-field { grid-column: span 7 / span 7 !important; margin: 0 6px 0 0 !important; }
				.point-of-sale-app > .items-selector > .filter-section > .item-group-field { grid-column: span 5 / span 5 !important; }
				.point-of-sale-app > .items-selector > .items-container { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }
				.point-of-sale-app > .items-selector .item-wrapper .item-display { height: 5rem !important; min-height: 5rem !important; }
				.point-of-sale-app > .customer-cart-container .dacs-walkin { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
				.point-of-sale-app .dacs-walkin-title { grid-column: 1 / -1; }
				.point-of-sale-app > .payment-container { padding: var(--padding-md) !important; }
				.point-of-sale-app > .payment-container > .payment-modes { flex-wrap: wrap !important; overflow: visible !important; }
				.point-of-sale-app > .payment-container .payment-mode-wrapper { flex: 1 1 100% !important; min-width: 0 !important; max-width: 100% !important; }
				.point-of-sale-app > .payment-container .mode-of-payment { width: 100% !important; min-width: 0 !important; }
				.point-of-sale-app > .payment-container .cash-shortcuts .shortcut { font-size: var(--text-xs) !important; padding: 4px 2px !important; white-space: nowrap; }
				.point-of-sale-app > .payment-container > .totals-section .total-label { font-size: var(--text-xs) !important; }
				.point-of-sale-app > .payment-container > .totals-section .value { font-size: var(--text-lg) !important; }
			}
`;
		document.head.appendChild(css);
	}
})();
