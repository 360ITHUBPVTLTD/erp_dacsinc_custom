// "Search item code or name" above the item list of every window, and of a row opened on a dashboard (AREAS)
// (docs/order-flow-dashboard.md › Search in item lists).
//
// Nothing to call: when a window or row opens (or redraws), each table with an Item / Raw Material / Finished Good column and more
// than MIN_ROWS(_WINDOW) lines gets the box. It only hides lines on the screen: ticks, quantities and what is created stay as they
// are, and the text beside the box says how many lines are hidden. A window that has its own search is left alone (some of
// them create from the visible lines only), and so is a table whose rows can't be read one by one (rowspan).
(() => {
	const MIN_ROWS = 5;          // a form's Items table and the lists on a page: from 6 lines
	const MIN_ROWS_WINDOW = 1;   // a window: from 2
	const ITEM_COLUMN = /\bitem\b|raw material|finished good|comes back as/i;
	// item lists on a page, outside a window: the document rows of Order Flow, a BOM item's raw materials, the trackers' rows
	const AREAS = ".of-doc-items-panel, .of-ewo-items-panel, .so-rm, .et-detail, .jt-detail";
	const norm = (s) => (s || "").toLowerCase().replace(/\s+/g, " ");

	// [[cell, first column, columns]] of each row, merged cells (rowspan / colspan) counted
	function cell_places(rows) {
		const taken = [];
		return [...rows].map((row) => {
			const places = [];
			let col = 0;
			const next = taken.slice();
			for (const cell of row.cells) {
				while (taken[col] > 0) col += 1;
				places.push([cell, col, cell.colSpan]);
				for (let i = 0; i < cell.colSpan; i += 1) next[col + i] = cell.rowSpan;
				col += cell.colSpan;
			}
			for (let i = 0; i < next.length; i += 1) taken[i] = Math.max(0, (next[i] || 0) - 1);
			return places;
		});
	}

	// [{els, text, group}]: one line of the list, with the text of its item columns. Rows joined by a merged cell are one
	// line; a full-width row is the heading of the lines under it.
	function read_table(table) {
		const first = table.tBodies[0] && table.tBodies[0].rows[0];
		const loose = !table.tHead && first && first.cells.length > 1 && [...first.cells].every((c) => c.tagName === "TH") ? first : null;
		const head = table.tHead ? [...table.tHead.rows] : loose ? [loose] : [];
		const columns = new Set();
		let width = 0;
		cell_places(head).forEach((row) => row.forEach(([cell, col, span]) => {
			width = Math.max(width, col + span);
			if (ITEM_COLUMN.test(cell.textContent)) for (let i = 0; i < span; i += 1) columns.add(col + i);
		}));
		if (!columns.size) return null;
		const lines = [];
		let group = null;
		for (const body of table.tBodies) {
			const rows = [...body.rows].filter((el) => el !== loose);
			let line = null, joined = 0;
			cell_places(rows).forEach((places, n) => {
				const el = rows[n];
				if (!joined && places.length === 1 && width > 1) { group = el; return; }
				const cells = places.filter(([, col, span]) => { for (let i = 0; i < span; i += 1) if (columns.has(col + i)) return true; return false; }).map((p) => p[0]);
				if (!joined) {
					line = { els: [], cells: [], group };
					line.text = ((l) => () => norm(l.cells.map((c) => c.textContent).join(" ")))(line);
					lines.push(line);
				}
				line.els.push(el);
				line.cells.push(...cells);
				joined = Math.max(joined - 1, ...places.map(([cell]) => cell.rowSpan - 1), 0);
			});
		}
		return lines;
	}

	const read_list = (ul) => [...ul.children].map((el) => ({ els: [el], group: null, text: () => norm(el.textContent) }));

	// Frappe's editable table in a window (Make Kit, Create Embroidery Transfer …). From 20 lines Frappe shows its own search row.
	// A line without an item yet, or the one being typed in, is never hidden.
	function read_grid(el) {
		if (el.querySelector(".filter-row input")) return null;
		const lines = [];
		for (const row of el.querySelectorAll(".grid-body .rows > .grid-row")) {
			const grid_row = $(row).data("grid_row");
			if (!grid_row || !grid_row.doc) return null;
			const fields = (grid_row.docfields || []).filter((df) => !df.hidden && ["Link", "Data"].includes(df.fieldtype)
				&& (df.options === "Item" || ITEM_COLUMN.test(df.label || "")));
			if (!fields.length) return null;
			lines.push({ els: [row], group: null, text: () => norm(fields.map((df) => grid_row.doc[df.fieldname] || "").join(" ")),
				keep: () => !fields.some((df) => grid_row.doc[df.fieldname]) || row.contains(document.activeElement) });
		}
		return lines;
	}

	function apply(box) {
		const words = norm(box.input.value).trim().split(" ").filter(Boolean);
		const lines = box.read() || [];
		const groups = new Map();
		let shown = 0;
		lines.forEach((l) => {
			const text = words.length ? l.text() : "";
			const show = words.every((w) => text.includes(w)) || !!(l.keep && l.keep());
			l.els.forEach((el) => el.classList.toggle("dacs-is-hidden", !show));
			shown += show ? 1 : 0;
			if (l.group) groups.set(l.group, groups.get(l.group) || show);
		});
		groups.forEach((show, el) => el.classList.toggle("dacs-is-hidden", !show));
		box.on = words.length > 0;
		const note = !box.on ? __("{0} items", [lines.length])
			: shown === lines.length ? __("All {0} items match", [shown])
			: __("Showing {0} of {1}. Hidden items stay as they are.", [shown, lines.length]);
		if (box.note.textContent !== note) box.note.textContent = note;   // else the watcher would start over each time
	}

	function add_box(target, read, root) {
		const bar = document.createElement("div");
		bar.className = "dacs-item-search";
		bar.innerHTML = `<input type="text" class="form-control input-sm" autocomplete="off"><span class="text-muted"></span>`;
		const box = { bar, target, read, input: bar.firstChild, note: bar.lastChild, on: false };
		box.input.placeholder = __("Search item code or name");
		box.input.addEventListener("input", () => apply(box));
		// Enter must not press the window's main button
		box.input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); } });
		// above the box the table scrolls in, if it has one
		let at = target;
		while (at.parentElement !== root && at.parentElement.children.length === 1 && !at.parentElement.matches(".modal-body, .frappe-control, .form-column, form")) at = at.parentElement;
		at.parentElement.insertBefore(bar, at);
		target.__dacs_search = box;
		const is_grid = target.matches(".form-grid");
		const head_tick = is_grid ? '.grid-heading-row input[type="checkbox"]' : 'thead input[type="checkbox"]';
		if (is_grid || target.tHead) {
			// "tick all" while searching ticks the lines on the screen only
			const only_shown = (e) => {
				const all = e.target;
				if (!box.on || !all.matches || !all.matches(head_tick) || all.closest(is_grid ? ".form-grid" : "table") !== target) return;
				e.stopPropagation();
				if (e.type !== "change") return;
				const want = all.checked;   // the window's own handler may change the head box while the lines are clicked
				(box.read() || []).filter((l) => !l.els[0].classList.contains("dacs-is-hidden")).forEach((l) => {
					const one = l.els[0].querySelector(is_grid ? ".grid-row-check" : 'input[type="checkbox"]');
					if (one && !one.disabled && one.checked !== want) one.click();
				});
			};
			["click", "change"].forEach((t) => target.addEventListener(t, only_shown, true));
		}
		apply(box);
	}

	function has_own_search(root) {
		return [...root.querySelectorAll("input")].some((i) => !i.closest(".dacs-item-search")
			&& !i.closest(".form-grid") && (i.type === "search" || /search/i.test(i.placeholder || "") || /search/i.test(i.dataset.fieldname || "")));
	}

	function scan(root) {
		const own = has_own_search(root);
		const is_modal = root.matches(".modal");
		root.querySelectorAll(is_modal ? ".modal-body table, .modal-body ul.dacs-item-list, .modal-body .form-grid" : "table").forEach((t) => {
			const outer = t.parentElement.closest("table, .form-grid");
			if (t.closest(".datatable, .ql-editor") || (outer && root.contains(outer))) return;
			const read = t.tagName === "UL" ? () => read_list(t) : t.tagName === "TABLE" ? () => read_table(t) : () => read_grid(t);
			const box = t.__dacs_search;
			if (box && box.bar.isConnected) {
				if (read()) return apply(box);
				box.bar.remove();   // Frappe's own search row took over
				return;
			}
			const lines = own ? null : read();
			if (lines && lines.length > (is_modal ? MIN_ROWS_WINDOW : MIN_ROWS)) add_box(t, read, root);
		});
		// the table was redrawn: its old box goes
		root.querySelectorAll(".dacs-item-search").forEach((bar) => {
			const used = [...root.querySelectorAll("table, ul.dacs-item-list, .form-grid")].some((t) => t.__dacs_search && t.__dacs_search.bar === bar);
			if (!used) bar.remove();
		});
	}

	function watch(el, run) {
		if (el.__dacs_watch) return;
		el.__dacs_watch = true;
		let timer = null;
		const later = () => { clearTimeout(timer); timer = setTimeout(() => { if (el.isConnected) run(el); }, 120); };
		new MutationObserver(later).observe(el, { childList: true, subtree: true });
		later();
	}

	// The Items table of a form. It can have more than one page, so the table itself is given the matching lines only, the way
	// Frappe's own search row does it; the document keeps every line. Adding a line ends the search. While searching, lines
	// can't be dragged and "Delete All" is hidden, as both work on the whole table.
	const FORMS = ["Sales Order", "Material Request", "Purchase Order", "Delivery Note", "Sales Invoice"];

	function form_search(frm, tries) {
		const field = frm.fields_dict.items, grid = field && field.grid;
		if (!grid) return;
		if (!grid.wrapper || !grid.form_grid) {   // some forms draw the table after the refresh event
			if ((tries || 0) < 40) setTimeout(() => form_search(frm, (tries || 0) + 1), 250);
			return;
		}
		const all = () => (frm.doc.items || []);
		let s = grid.__dacs_search;
		if (!s) {
			s = grid.__dacs_search = { words: [], keep: null, total: 0, bar: $(`<div class="dacs-item-search"><input type="text"
				class="form-control input-sm" autocomplete="off"><span class="text-muted"></span></div>`) };
			s.input = s.bar.find("input").attr("placeholder", __("Search item code or name"));
			grid.wrapper.find(".form-grid-container").first().before(s.bar);
			const text = (d) => norm([d.item_code, d.item_name, d.fg_item].filter(Boolean).join(" "));
			s.matches = (d) => s.words.every((w) => text(d).includes(w));
			s.show = () => {
				const on = s.words.length > 0, n = all().length;
				s.bar.toggle(on || n > MIN_ROWS);
				s.bar.find("span").text(!on ? __("{0} items", [n]) : __("Showing {0} of {1}. Hidden items stay in the document.", [(grid.data || []).length, n]));
				grid.wrapper.toggleClass("dacs-searching", on);
				if (grid.grid_sortable) grid.grid_sortable.option("disabled", on);
			};
			s.set = (value) => {
				s.words = norm(value).trim().split(" ").filter(Boolean);
				s.keep = s.words.length ? new Set(all().filter(s.matches).map((d) => d.name)) : null;
				s.total = all().length;
				if (grid.grid_pagination) grid.grid_pagination.page_index = 1;
				grid.refresh();
			};
			const get_data = grid.get_data;
			grid.get_data = function () {
				const data = get_data.apply(this, arguments);
				setTimeout(s.show);
				if (!s.words.length || !data) return data;
				if (all().length > s.total) {   // a line was added: show everything again
					s.words = []; s.keep = null; s.input.val("");
					return data;
				}
				s.total = all().length;
				// a line on the screen stays there while its item is being changed
				return data.filter((d) => s.keep.has(d.name) || s.matches(d));
			};
			s.input.on("input", frappe.utils.debounce(() => s.set(s.input.val()), 200));
			s.input.on("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); e.stopPropagation(); });
		}
		if (s.docname !== frm.doc.name) {
			const first = s.docname === undefined;
			s.docname = frm.doc.name;
			s.input.val("");
			if (!first && s.words.length) s.set("");
		}
		s.show();
	}
	$(document).on("form-refresh", (e, frm) => { if (frm && FORMS.includes(frm.doctype)) form_search(frm); });

	const style = document.createElement("style");
	style.textContent = `.dacs-item-search { display:flex; flex-wrap:wrap; align-items:center; gap:4px 12px; margin:4px 0 8px; font-size:12px; }
		.dacs-item-search input { max-width:280px; }
		.dacs-is-hidden, .dacs-searching .grid-remove-all-rows { display:none !important; }`;
	document.head.appendChild(style);

	$(document).on("show.bs.modal shown.bs.modal", ".modal", function () { watch(this, scan); });
	$(document).on("page-change", () => {
		const route = (frappe.get_route && frappe.get_route()) || [];
		const on = ["order-flow", "embroidery-tracker", "jobber-tracker"].includes(route[0]) || (route[0] === "Form" && route[1] === "Sales Order");
		const page = on && frappe.container && frappe.container.page;
		if (page) watch(page, (el) => el.querySelectorAll(AREAS).forEach(scan));
	});
})();
