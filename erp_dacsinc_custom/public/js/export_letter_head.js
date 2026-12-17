// Letter head on report / list Print and PDF (docs/export-letter-head.md).
// Frappe's print settings dialog (query report, Report Builder, tree view) starts with "With Letter head"
// unticked and the company's default letter head, which is empty here. Tick it and pick the export letter
// head (Admin Settings › Letter Head on Exports) from frappe.boot.dacs_export_letter_head. That boot entry
// also carries the letter head's HTML: frappe.boot.letter_heads is empty for users who can't read Letter Head,
// and a ticked box would otherwise print nothing.
(function () {
    if (!frappe.ui || typeof frappe.ui.get_print_settings !== 'function' || frappe.ui.get_print_settings.__dacs_lh) return;
    const original = frappe.ui.get_print_settings;

    const wrapped = function (pdf, callback, letter_head, pick_columns, has_filters) {
        const lh = frappe.boot && frappe.boot.dacs_export_letter_head;
        if (!lh || !lh.header) return original.apply(this, arguments);
        const d = original.call(this, pdf, (settings) => {
            if (settings.with_letter_head && !(settings.letter_head && settings.letter_head.header)) {
                settings.letter_head = { header: lh.header, footer: lh.footer };
            }
            callback(settings);
        }, letter_head || lh.name, pick_columns, has_filters);
        if (d && typeof d.set_value === 'function') {
            d.set_value('with_letter_head', 1);
            if (!d.get_value('letter_head')) d.set_value('letter_head', letter_head || lh.name);
        }
        return d;
    };
    wrapped.__dacs_lh = true;
    frappe.ui.get_print_settings = wrapped;
})();
