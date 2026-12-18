"""Store Daily Ops and Sales — one row per store per day.

Shows POS sales aggregated by (posting_date, pos_profile) together with every
field from the linked POS Closing Entry (shift times, cash counts, short/extra,
handover, left in drawer, JE).

Three queries avoid fan-out:
  1. invoice-level aggregation on tabSales Invoice
  2. payment-mode split on tabSales Invoice Payment
  3. POS Closing Entry with all custom cash fields

Merged in Python by (date, pos_profile) key.
"""

import json
import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate, nowdate


# ---------------------------------------------------------------------------
# Whitelisted helper — bills popup
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_invoices_for_day(posting_date, pos_profile):
    return frappe.db.sql("""
        SELECT si.name, si.customer_name, si.grand_total, si.is_return,
               GROUP_CONCAT(DISTINCT sip.mode_of_payment
                            ORDER BY sip.mode_of_payment SEPARATOR ', ') AS mop
        FROM `tabSales Invoice` si
        LEFT JOIN `tabSales Invoice Payment` sip ON sip.parent = si.name
        WHERE si.is_pos = 1 AND si.docstatus = 1
          AND si.posting_date = %(d)s AND si.pos_profile = %(p)s
        GROUP BY si.name
        ORDER BY si.name
    """, {"d": posting_date, "p": pos_profile}, as_dict=True)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def execute(filters=None):
    filters = frappe._dict(filters or {})

    # Unpack DateRange → from_date / to_date
    dr = filters.get("date_range") or []
    if isinstance(dr, str):
        try:
            dr = json.loads(dr)
        except Exception:
            dr = []
    from_date = getdate(dr[0] if dr and len(dr) >= 2 and dr[0] else "2000-01-01")
    to_date   = getdate(dr[1] if dr and len(dr) >= 2 and dr[1] else nowdate())
    filters["from_date"] = str(from_date)
    filters["to_date"]   = str(to_date)

    all_rows = get_data(filters)

    # Post-query filters (computed fields)
    display_rows = all_rows
    closing_f = (filters.get("closing_status") or "").strip()
    if closing_f == "Open":
        display_rows = [r for r in display_rows if r.closing_status == "⚠ Open"]
    elif closing_f == "Closed":
        display_rows = [r for r in display_rows if r.closing_status == "✓ Closed"]

    cash_f = (filters.get("cash_status") or "").strip()
    if cash_f == "Short":
        display_rows = [r for r in display_rows if flt(r.cash_short_extra) < 0]
    elif cash_f == "Extra":
        display_rows = [r for r in display_rows if flt(r.cash_short_extra) > 0]
    elif cash_f == "Clean":
        display_rows = [r for r in display_rows if flt(r.cash_short_extra) == 0 and r.closing_status == "✓ Closed"]

    message = (
        _get_tiles_html(all_rows)
        + _get_store_summary_html(all_rows)
        + _get_invoice_detail_html(filters)
    )
    return columns(), display_rows, message


# ---------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------

def columns():
    cur = lambda fn, label, w: {
        "fieldname": fn, "label": _(label), "fieldtype": "Currency", "width": w
    }
    return [
        {"fieldname": "posting_date",       "label": _("Date"),           "fieldtype": "Date",     "width": 92},
        {"fieldname": "pos_profile",        "label": _("Store"),          "fieldtype": "Link",
         "options": "POS Profile",                                                                   "width": 125},
        {"fieldname": "period_start_date",  "label": _("Shift Opened"),   "fieldtype": "Datetime",  "width": 148},
        {"fieldname": "period_end_date",    "label": _("Shift Closed"),   "fieldtype": "Datetime",  "width": 148},
        {"fieldname": "closed_by",          "label": _("Closed By"),      "fieldtype": "Data",      "width": 110},
        {"fieldname": "bills_count",        "label": _("Bills"),          "fieldtype": "Int",       "width": 65},
        {"fieldname": "customers_count",    "label": _("Customers"),      "fieldtype": "Int",       "width": 85,
         "disable_total": 1},
        cur("net_sales",          "Net Sales",       108),
        cur("gross_sales",        "Gross Sales",     108),
        cur("total_discount",     "Discount",         85),
        cur("cash_amount",        "Cash",             95),
        cur("card_amount",        "Card",             95),
        cur("upi_amount",         "UPI",              95),
        cur("other_amount",       "Other",            85),
        {"fieldname": "returns_count",      "label": _("Returns"),        "fieldtype": "Int",       "width": 68},
        cur("returns_amount",     "Return Amt",       95),
        dict(cur("expected_cash",      "Expected Cash",   108), disable_total=1),
        dict(cur("cash_counted",       "Cash Counted",    108), disable_total=1),
        {"fieldname": "cash_short_extra",   "label": _("Short / Extra"),  "fieldtype": "Currency",  "width": 100},
        cur("cash_expense",       "Expense",          90),
        cur("cash_shortage",      "Cash Missing",    105),
        cur("cash_handed_over",   "Cash Out",         95),
        dict(cur("cash_left_in_drawer","Cash in Drawer",  115), disable_total=1),
        {"fieldname": "cash_journal_entry", "label": _("Cash JE"),        "fieldtype": "Link",
         "options": "Journal Entry",                                                                 "width": 130},
        {"fieldname": "closing_status",     "label": _("Closing"),        "fieldtype": "Data",      "width": 92},
        {"fieldname": "closing_entry",      "label": _("Closing Entry"),  "fieldtype": "Link",
         "options": "POS Closing Entry",                                                             "width": 155},
        {"fieldname": "opening_entry",      "label": _("Opening Entry"),  "fieldtype": "Link",
         "options": "POS Opening Entry",                                                             "width": 155},
    ]


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def get_data(filters):
    from_date = filters.get("from_date") or "2000-01-01"
    to_date   = filters.get("to_date")   or str(nowdate())
    store     = filters.get("store") or ""
    closed_by = filters.get("closed_by") or ""

    # -- Query 1: invoice aggregation ----------------------------------------
    inv_conds = [
        "si.is_pos = 1", "si.docstatus = 1",
        "si.posting_date >= %(from_date)s",
        "si.posting_date <= %(to_date)s",
    ]
    inv_params = {"from_date": str(from_date), "to_date": str(to_date)}
    if store:
        inv_conds.append("si.pos_profile = %(store)s")
        inv_params["store"] = store

    inv_rows = frappe.db.sql(f"""
        SELECT
            si.posting_date,
            si.pos_profile,
            COUNT(CASE WHEN si.is_return = 0 THEN 1 END)                      AS bills_count,
            COUNT(DISTINCT CASE WHEN si.is_return = 0 THEN si.customer END)   AS customers_count,
            SUM(CASE WHEN si.is_return = 0 THEN si.grand_total    ELSE 0 END) AS gross_sales,
            SUM(CASE WHEN si.is_return = 0 THEN si.discount_amount ELSE 0 END) AS total_discount,
            COUNT(CASE WHEN si.is_return = 1 THEN 1 END)                      AS returns_count,
            ABS(SUM(CASE WHEN si.is_return = 1 THEN si.grand_total ELSE 0 END)) AS returns_amount
        FROM `tabSales Invoice` si
        WHERE {" AND ".join(inv_conds)}
        GROUP BY si.posting_date, si.pos_profile
        ORDER BY si.posting_date DESC, si.pos_profile
    """, inv_params, as_dict=True)

    if not inv_rows:
        return []

    # -- Query 2: payment-mode split -----------------------------------------
    pay_conds = [
        "si.is_pos = 1", "si.docstatus = 1", "si.is_return = 0",
        "si.posting_date >= %(from_date)s",
        "si.posting_date <= %(to_date)s",
    ]
    pay_params = {"from_date": str(from_date), "to_date": str(to_date)}
    if store:
        pay_conds.append("si.pos_profile = %(store)s")
        pay_params["store"] = store

    pay_rows = frappe.db.sql(f"""
        SELECT
            si.posting_date,
            si.pos_profile,
            SUM(CASE WHEN SUBSTRING(sip.mode_of_payment,1,4) = 'Cash' THEN sip.amount ELSE 0 END) AS cash_amount,
            SUM(CASE WHEN SUBSTRING(sip.mode_of_payment,1,4) = 'Card' THEN sip.amount ELSE 0 END) AS card_amount,
            SUM(CASE WHEN SUBSTRING(sip.mode_of_payment,1,3) = 'UPI'  THEN sip.amount ELSE 0 END) AS upi_amount,
            SUM(sip.amount) AS total_payment
        FROM `tabSales Invoice` si
        JOIN `tabSales Invoice Payment` sip ON sip.parent = si.name
        WHERE {" AND ".join(pay_conds)}
        GROUP BY si.posting_date, si.pos_profile
    """, pay_params, as_dict=True)

    pay_map = {(str(p.posting_date), p.pos_profile): p for p in pay_rows}

    # -- Query 3: POS Closing Entry with all cash fields ---------------------
    clo_conds = [
        "docstatus = 1",
        "DATE(period_end_date) >= %(from_date)s",
        "DATE(period_end_date) <= %(to_date)s",
    ]
    clo_params = {"from_date": str(from_date), "to_date": str(to_date)}
    if store:
        clo_conds.append("pos_profile = %(store)s")
        clo_params["store"] = store
    if closed_by:
        clo_conds.append("`user` = %(closed_by)s")
        clo_params["closed_by"] = closed_by

    clo_rows = frappe.db.sql(f"""
        SELECT
            name                    AS closing_entry,
            pos_opening_entry       AS opening_entry,
            pos_profile,
            `user`                  AS closed_by,
            period_start_date,
            period_end_date,
            DATE(period_end_date)   AS closed_date,
            custom_expected_cash    AS expected_cash,
            custom_cash_counted     AS cash_counted,
            custom_cash_short_extra AS cash_short_extra,
            custom_cash_expense     AS cash_expense,
            custom_cash_shortage    AS cash_shortage,
            custom_cash_handed_over AS cash_handed_over,
            custom_cash_left_in_drawer AS cash_left_in_drawer,
            custom_cash_journal_entry  AS cash_journal_entry
        FROM `tabPOS Closing Entry`
        WHERE {" AND ".join(clo_conds)}
        ORDER BY period_end_date DESC
    """, clo_params, as_dict=True)

    # Latest closing entry per (date, profile)
    closed_map = {}
    for c in clo_rows:
        key = (str(c.closed_date), c.pos_profile)
        if key not in closed_map:
            closed_map[key] = c

    # -- Merge ----------------------------------------------------------------
    out = []
    for r in inv_rows:
        date_str = str(r.posting_date)
        key = (date_str, r.pos_profile)
        p = pay_map.get(key)
        c = closed_map.get(key)

        gross   = flt(r.gross_sales)
        cash    = flt(p.cash_amount)   if p else 0.0
        card    = flt(p.card_amount)   if p else 0.0
        upi     = flt(p.upi_amount)    if p else 0.0
        total_p = flt(p.total_payment) if p else 0.0
        other   = max(0.0, total_p - cash - card - upi)
        ret_amt = flt(r.returns_amount)

        out.append(frappe._dict(
            posting_date       = r.posting_date,
            pos_profile        = r.pos_profile,
            period_start_date  = c.period_start_date  if c else None,
            period_end_date    = c.period_end_date     if c else None,
            closed_by          = c.closed_by           if c else "",
            bills_count        = int(r.bills_count or 0),
            customers_count    = int(r.customers_count or 0),
            gross_sales        = gross,
            total_discount     = flt(r.total_discount),
            net_sales          = flt(gross - ret_amt),
            cash_amount        = cash,
            card_amount        = card,
            upi_amount         = upi,
            other_amount       = other,
            returns_count      = int(r.returns_count or 0),
            returns_amount     = ret_amt,
            expected_cash      = flt(c.expected_cash)      if c else 0.0,
            cash_counted       = flt(c.cash_counted)       if c else 0.0,
            cash_short_extra   = flt(c.cash_short_extra)   if c else 0.0,
            cash_expense       = flt(c.cash_expense)       if c else 0.0,
            cash_shortage      = flt(c.cash_shortage)      if c else 0.0,
            cash_handed_over   = flt(c.cash_handed_over)   if c else 0.0,
            cash_left_in_drawer= flt(c.cash_left_in_drawer)if c else 0.0,
            cash_journal_entry = c.cash_journal_entry      if c else "",
            closing_status     = "✓ Closed" if c else "⚠ Open",
            closing_entry      = c.closing_entry           if c else "",
            opening_entry      = c.opening_entry           if c else "",
        ))
    return out


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _lakh_fmt(v):
    v = flt(v)
    if abs(v) >= 100000:
        return "₹{:.2f}L".format(v / 100000)
    return "₹{:,.0f}".format(v)


# ---------------------------------------------------------------------------
# KPI Tiles
# ---------------------------------------------------------------------------

def _get_tiles_html(data):
    if not data:
        return ""

    total_bills    = sum(r.bills_count for r in data)
    gross_sales    = sum(flt(r.gross_sales) for r in data)
    returns_total  = sum(flt(r.returns_amount) for r in data)
    net_sales      = sum(flt(r.net_sales) for r in data)
    cash_total     = sum(flt(r.cash_amount) for r in data)
    upi_card_total = sum(flt(r.upi_amount) + flt(r.card_amount) for r in data)
    returns_count  = sum(r.returns_count for r in data)
    stores_active  = len({r.pos_profile for r in data})
    avg_bill       = flt(net_sales / total_bills, 2) if total_bills else 0.0
    unclosed       = sum(1 for r in data if r.closing_status == "⚠ Open")
    total_short    = sum(flt(r.cash_short_extra) for r in data if flt(r.cash_short_extra) < 0)

    unclosed_color = "#b91c1c" if unclosed else "#15803d"
    unclosed_bg    = "#fef2f2" if unclosed else "#f0fdf4"

    cards = [
        ("Total Bills",     total_bills,              _lakh_fmt(gross_sales) + " gross",       "#1d4ed8", "#eff6ff"),
        ("Net Sales",       _lakh_fmt(net_sales),     _lakh_fmt(returns_total) + " returned",  "#15803d", "#f0fdf4"),
        ("Cash Collected",  _lakh_fmt(cash_total),    "cash payments",                         "#b45309", "#fffbeb"),
        ("UPI / Card",      _lakh_fmt(upi_card_total),"digital payments",                      "#4338ca", "#eef2ff"),
        ("Returns",         returns_count,            _lakh_fmt(returns_total) + " value",     "#b91c1c", "#fef2f2"),
        ("Avg Bill Value",  _lakh_fmt(avg_bill),      f"across {total_bills} bills",           "#0e7490", "#ecfeff"),
        ("Unclosed Shifts", unclosed,                 "shifts not yet closed",                 unclosed_color, unclosed_bg),
        ("Cash Shortfall",  _lakh_fmt(abs(total_short)) if total_short else "—",
                            "total cash short across shifts",                                  "#b91c1c" if total_short else "#6b7280",
                            "#fef2f2" if total_short else "#f9fafb"),
    ]

    tile_style = (
        "flex:1 1 118px;max-width:190px;padding:14px 13px 12px;border-radius:10px;"
        "position:relative;overflow:hidden;"
        "box-shadow:0 2px 6px rgba(0,0,0,.07),0 5px 16px rgba(0,0,0,.08);"
    )
    html = ['<div style="display:flex;gap:10px;flex-wrap:wrap;margin:10px 0 14px;padding:2px;">']
    for label, main_val, sub_val, color, bg in cards:
        html.append(
            f'<div style="{tile_style}background:{bg};">'
            f'<div style="position:absolute;top:0;left:0;right:0;height:4px;'
            f'background:{color};border-radius:10px 10px 0 0;"></div>'
            f'<div style="font-size:22px;font-weight:800;color:{color};line-height:1.1;">'
            f'{main_val}</div>'
            f'<div style="font-size:10px;font-weight:700;color:#6b7280;'
            f'letter-spacing:.4px;text-transform:uppercase;margin-top:5px;">{label}</div>'
            f'<div style="font-size:11px;color:#9ca3af;margin-top:3px;">{sub_val}</div>'
            f'</div>'
        )
    html.append("</div>")
    return "".join(html)


# ---------------------------------------------------------------------------
# Store Summary
# ---------------------------------------------------------------------------

def _get_store_summary_html(data):
    if not data:
        return ""

    from collections import defaultdict
    summary = defaultdict(lambda: {
        "days": set(), "bills": 0,
        "gross": 0.0, "net": 0.0,
        "cash": 0.0, "card": 0.0, "upi": 0.0, "other": 0.0,
        "returns_count": 0, "returns_amt": 0.0,
        "closed_days": 0, "total_short": 0.0,
    })
    for r in data:
        s = summary[r.pos_profile]
        s["days"].add(str(r.posting_date))
        s["bills"]         += r.bills_count
        s["gross"]         += flt(r.gross_sales)
        s["net"]           += flt(r.net_sales)
        s["cash"]          += flt(r.cash_amount)
        s["card"]          += flt(r.card_amount)
        s["upi"]           += flt(r.upi_amount)
        s["other"]         += flt(r.other_amount)
        s["returns_count"] += r.returns_count
        s["returns_amt"]   += flt(r.returns_amount)
        if r.closing_status == "✓ Closed":
            s["closed_days"] += 1
        if flt(r.cash_short_extra) < 0:
            s["total_short"] += flt(r.cash_short_extra)

    if not summary:
        return ""

    cols = [
        ("Store",       "left"),
        ("Days",        "center"),
        ("Bills",       "center"),
        ("Cash",        "right"),
        ("UPI / Card",  "right"),
        ("Returns",     "center"),
        ("Net Sales",   "right"),
        ("Cash Short",  "right"),
        ("Closing",     "center"),
    ]
    th = "".join(
        f"<th style='padding:10px 14px;text-align:{a};font-weight:600;font-size:11px;"
        f"letter-spacing:.4px;text-transform:uppercase;'>{h}</th>"
        for h, a in cols
    )
    head = f"<thead><tr style='background:#1d4ed8;color:#fff;'>{th}</tr></thead>"

    body = []
    for i, store in enumerate(sorted(summary.keys(), key=lambda k: -summary[k]["net"])):
        s      = summary[store]
        days   = len(s["days"])
        bills  = s["bills"]
        net    = s["net"]
        cash   = s["cash"]
        upi_card = s["upi"] + s["card"]
        ret_c  = s["returns_count"]
        closed = s["closed_days"]
        short  = s["total_short"]
        close_pct = int(round(closed / days * 100)) if days else 0
        close_color = "#15803d" if close_pct >= 100 else ("#b45309" if close_pct >= 80 else "#b91c1c")
        short_color = "#b91c1c" if short < 0 else "#9ca3af"
        short_disp  = _lakh_fmt(abs(short)) if short < 0 else "—"

        bg  = "#ffffff" if i % 2 == 0 else "#f8fafc"
        td  = "padding:9px 14px;border-bottom:1px solid #eef2f7;"
        tdc = td + "text-align:center;"
        tdr = td + "text-align:right;"

        body.append(
            f"<tr style='background:{bg};'>"
            f"<td style='{td}font-weight:500;'>{frappe.utils.escape_html(str(store))}</td>"
            f"<td style='{tdc}'>{days}</td>"
            f"<td style='{tdc}'>{bills}</td>"
            f"<td style='{tdr}'>{_lakh_fmt(cash)}</td>"
            f"<td style='{tdr}'>{_lakh_fmt(upi_card)}</td>"
            f"<td style='{tdc}color:{'#b91c1c' if ret_c else '#9ca3af'};"
            f"font-weight:{'600' if ret_c else '400'};'>{ret_c}</td>"
            f"<td style='{tdr}font-weight:600;'>{_lakh_fmt(net)}</td>"
            f"<td style='{tdr}color:{short_color};font-weight:{'600' if short < 0 else '400'};'>{short_disp}</td>"
            f"<td style='{tdc}color:{close_color};font-weight:700;'>{close_pct}%</td>"
            f"</tr>"
        )

    table = (
        f"<table style='border-collapse:collapse;width:100%;font-size:13px;background:#fff;'>"
        f"{head}<tbody>{''.join(body)}</tbody></table>"
    )
    return (
        "<details style='margin:4px 0 16px;border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;'>"
        "<summary style='cursor:pointer;font-weight:600;font-size:14px;color:#1d4ed8;"
        "padding:11px 14px;background:#f8fafc;'>"
        f"Store Summary <span style='color:#94a3b8;font-weight:400;'>({len(summary)} stores)</span>"
        "</summary>"
        f"<div style='max-height:380px;overflow-y:auto;overflow-x:auto;'>{table}</div>"
        "</details>"
    )


# ---------------------------------------------------------------------------
# Invoice Detail — collapsible, max 300 rows
# ---------------------------------------------------------------------------

def _get_invoice_detail_html(filters):
    from_date = filters.get("from_date") or "2000-01-01"
    to_date   = filters.get("to_date")   or str(nowdate())
    store     = filters.get("store") or ""

    conds  = ["si.is_pos = 1", "si.docstatus = 1",
              "si.posting_date >= %(from_date)s", "si.posting_date <= %(to_date)s"]
    params = {"from_date": str(from_date), "to_date": str(to_date)}
    if store:
        conds.append("si.pos_profile = %(store)s")
        params["store"] = store

    rows = frappe.db.sql(f"""
        SELECT
            si.name AS sales_invoice, si.posting_date, si.pos_profile,
            si.customer_name, si.grand_total, si.is_return,
            GROUP_CONCAT(DISTINCT sip.mode_of_payment
                         ORDER BY sip.mode_of_payment SEPARATOR ', ') AS mop
        FROM `tabSales Invoice` si
        LEFT JOIN `tabSales Invoice Payment` sip ON sip.parent = si.name
        WHERE {" AND ".join(conds)}
        GROUP BY si.name
        ORDER BY si.posting_date DESC, si.pos_profile, si.name DESC
        LIMIT 301
    """, params, as_dict=True)

    if not rows:
        return ""

    truncated = len(rows) > 300
    if truncated:
        rows = rows[:300]

    th_s = ("padding:8px 10px;background:#1d4ed8;color:#fff;font-weight:600;"
            "font-size:11px;letter-spacing:.4px;text-transform:uppercase;white-space:nowrap;")
    hdr = (
        f"<tr><th style='{th_s}'>#</th><th style='{th_s}'>Date</th>"
        f"<th style='{th_s}'>Store</th><th style='{th_s}'>Invoice No</th>"
        f"<th style='{th_s}'>Customer</th>"
        f"<th style='{th_s}text-align:right;'>Amount</th>"
        f"<th style='{th_s}'>Type</th><th style='{th_s}'>Payment</th></tr>"
    )
    rows_html = ""
    for i, r in enumerate(rows, 1):
        url        = "/app/sales-invoice/{}".format(frappe.utils.cstr(r.sales_invoice).replace(" ", "%20"))
        is_return  = int(r.is_return or 0)
        type_color = "#b91c1c" if is_return else "#4338ca"
        type_bg    = "#fef2f2" if is_return else "#eef2ff"
        amt_color  = "#b91c1c" if is_return else "inherit"
        bg         = "#ffffff" if i % 2 == 0 else "#f8fafc"
        rows_html += (
            f"<tr style='background:{bg};border-bottom:1px solid #f3f4f6;'>"
            f"<td style='padding:5px 8px;color:#9ca3af;font-size:11px;'>{i}</td>"
            f"<td style='padding:5px 8px;white-space:nowrap;'>{r.posting_date}</td>"
            f"<td style='padding:5px 8px;'>{frappe.utils.escape_html(r.pos_profile or '—')}</td>"
            f"<td style='padding:5px 8px;'>"
            f"<a href='{url}' style='color:#1d4ed8;font-weight:600;text-decoration:none;'>"
            f"{frappe.utils.escape_html(r.sales_invoice)}</a></td>"
            f"<td style='padding:5px 8px;'>{frappe.utils.escape_html(r.customer_name or '—')}</td>"
            f"<td style='padding:5px 8px;text-align:right;color:{amt_color};'>"
            f"{_lakh_fmt(abs(flt(r.grand_total)))}</td>"
            f"<td style='padding:5px 8px;'>"
            f"<span style='color:{type_color};background:{type_bg};font-size:10px;"
            f"font-weight:700;border-radius:4px;padding:2px 6px;'>"
            f"{'Return' if is_return else 'POS'}</span></td>"
            f"<td style='padding:5px 8px;'>{frappe.utils.escape_html(r.mop or '—')}</td>"
            f"</tr>"
        )

    total = len(rows)
    truncated_note = " — first 300 shown" if truncated else ""
    table = (
        f"<table style='border-collapse:collapse;width:100%;font-size:12px;background:#fff;'>"
        f"<thead>{hdr}</thead><tbody>{rows_html}</tbody></table>"
    )
    return (
        "<details style='margin:4px 0 16px;border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;'>"
        "<summary style='cursor:pointer;font-weight:600;font-size:14px;color:#1d4ed8;"
        "padding:11px 14px;background:#f8fafc;'>"
        f"Invoice Detail <span style='color:#94a3b8;font-weight:400;'>"
        f"({total} entries{truncated_note})</span>"
        "</summary>"
        f"<div style='max-height:420px;overflow-y:auto;overflow-x:auto;'>{table}</div>"
        "</details>"
    )
