// Live totals for editable-qty tables (display only).
//
// Mark a footer cell (or any element) inside a <table> with class `cc-live-total`
// and `data-sum="<css selector of the qty inputs in that table>"`. Whenever one of
// those inputs changes, this sums the (enabled, > 0) inputs and writes the number
// into the cell — so a Send Qty / Qty to Receive / Receive Qty total updates as the
// user types. Optional `data-dp="2"` sets decimal places (default: rounded integer).
// A cell with `data-count="<selector>"` gets the count of such inputs instead.
//
// One document-level delegated handler, bound once for the whole desk — it does work
// only for tables that actually carry a cc-live-total cell, so it is inert everywhere
// else and never touches the inputs or any submit logic.
(function () {
	if (window.__cc_live_total_bound) return;
	window.__cc_live_total_bound = true;

	function recompute($table) {
		$table.find(".cc-live-total").each(function () {
			const $cell = $(this);
			const sum_sel = $cell.data("sum");
			const count_sel = $cell.data("count");
			const sel = sum_sel || count_sel;
			if (!sel) return;
			let sum = 0,
				cnt = 0;
			$table.find(sel).each(function () {
				if ($(this).is(":disabled")) return;
				const v = parseFloat($(this).val());
				if (!isNaN(v) && v > 0) {
					cnt++;
					sum += v;
				}
			});
			if (count_sel && !sum_sel) {
				$cell.text(String(cnt));
			} else {
				const dp = $cell.data("dp");
				$cell.text(dp != null ? sum.toFixed(dp) : String(Math.round(sum)));
			}
		});
	}

	$(document).on("input change keyup", 'table input[type="number"]', function () {
		const $table = $(this).closest("table");
		if ($table.find(".cc-live-total").length) recompute($table);
	});

	// A checkbox can enable/disable a row's qty input (e.g. Send to Embroidery) without
	// firing an input event on it, so recompute on those too.
	$(document).on("change", 'table input[type="checkbox"]', function () {
		const $table = $(this).closest("table");
		if ($table.find(".cc-live-total").length) setTimeout(() => recompute($table), 0);
	});

	// First pass when a dialog opens, so the total reflects the actual enabled inputs.
	$(document).on("shown.bs.modal", ".modal", function () {
		$(this).find("table").each(function () {
			if ($(this).find(".cc-live-total").length) recompute($(this));
		});
	});
})();
