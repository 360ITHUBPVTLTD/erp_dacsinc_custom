import frappe
from frappe.utils import getdate, nowdate

from erp_dacsinc_custom.report_schedule import DAILY_TIME, WEEKLY_DAY, WEEKLY_TIME

VALUES = {
	"ewo_report_time": DAILY_TIME, "jobber_report_time": DAILY_TIME,
	"ewo_weekly_day": WEEKLY_DAY, "ewo_weekly_time": WEEKLY_TIME,
	"jobber_weekly_day": WEEKLY_DAY, "jobber_weekly_time": WEEKLY_TIME,
}


def execute():
	"""Show the send times in Admin Settings (a new field on an existing Single doesn't pick up its default), and if the
	old fixed 6 PM jobs already sent today's emails, don't send them again."""
	for field, value in VALUES.items():
		if not frappe.db.sql("""SELECT 1 FROM tabSingles WHERE doctype = 'Admin Settings' AND field = %s
				AND IFNULL(value, '') != ''""", field):
			frappe.db.set_single_value("Admin Settings", field, value)
	for key, method in (("embroidery_daily", "embroidery_report"), ("jobber_daily", "jobber_report")):
		last = frappe.db.get_value("Scheduled Job Type", {"method": f"erp_dacsinc_custom.{method}.send_daily"}, "last_execution")
		if last and getdate(last) == getdate(nowdate()):
			frappe.db.set_global(f"report_sent_{key}", nowdate())
