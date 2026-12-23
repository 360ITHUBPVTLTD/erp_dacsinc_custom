"""When the embroidery and jobber report emails go out (docs/report-emails.md).

The send time (and the day, for the weekly ones) is set in Admin Settings › General, so one job runs every few minutes
(hooks.py, "all") and sends whatever has become due. Each email goes once per day it is due on.
"""

from datetime import datetime, time, timedelta

import frappe
from frappe.utils import add_days, cint, get_datetime, get_timedelta, getdate, now_datetime

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DAILY_TIME, WEEKLY_TIME, WEEKLY_DAY = "18:00:00", "18:30:00", "Saturday"
# an email whose time passed while the server was down still goes, up to this long after; later it waits for its next
# turn (so moving a time to earlier in the day, or ticking a report on at night, doesn't send at once)
CATCH_UP = timedelta(hours=2)

# key → (function that sends it, settings field prefix, weekly)
REPORTS = {
	"embroidery_daily": ("erp_dacsinc_custom.embroidery_report.send_scheduled", "ewo_report", False),
	"jobber_daily": ("erp_dacsinc_custom.jobber_report.send_scheduled", "jobber_report", False),
	"embroidery_weekly": ("erp_dacsinc_custom.weekly_report.send_embroidery", "ewo_weekly", True),
	"jobber_weekly": ("erp_dacsinc_custom.weekly_report.send_jobber", "jobber_weekly", True),
}


def _raw(field):
	"""The stored value: get_single_value turns an empty Time into midnight."""
	row = frappe.db.sql("SELECT value FROM tabSingles WHERE doctype = 'Admin Settings' AND field = %s", field)
	return (row[0][0] or "").strip() if row else ""


def send_time(key):
	_method, prefix, weekly = REPORTS[key]
	return get_timedelta(_raw(f"{prefix}_time") or (WEEKLY_TIME if weekly else DAILY_TIME))


def send_day(key):
	day = _raw(f"{REPORTS[key][1]}_day")
	return day if day in DAYS else WEEKLY_DAY


def when_text(key):
	"""'daily at 6:00 PM' / 'every Saturday at 6:30 PM', for the emails' last line."""
	at = (datetime.min + send_time(key)).strftime("%I:%M %p").lstrip("0")
	return f"every {send_day(key)} at {at}" if REPORTS[key][2] else f"daily at {at}"


def due_slot(key, now):
	"""The date this email is due for right now, or None. Yesterday is looked at too: a time just before midnight."""
	last = frappe.db.get_global(f"report_sent_{key}")
	for slot in (getdate(now), getdate(add_days(now, -1))):
		if REPORTS[key][2] and DAYS[slot.weekday()] != send_day(key):
			continue
		at = datetime.combine(slot, time.min) + send_time(key)
		if at <= now < at + CATCH_UP and (not last or getdate(last) < slot):
			return slot
	return None


def run_due(now=None):
	"""Scheduler, every few minutes."""
	now = get_datetime(now) if now else now_datetime()
	for key, (method, prefix, _weekly) in REPORTS.items():
		if not cint(_raw(f"{prefix}_enabled")):
			continue
		slot = due_slot(key, now)
		if not slot:
			continue
		# marked before sending, so a slow or failing email is never sent twice
		frappe.db.set_global(f"report_sent_{key}", str(slot))
		frappe.db.commit()
		frappe.enqueue(method, queue="default", timeout=900, day=str(slot))
