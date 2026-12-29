# Copyright (c) 2026, Pankaj and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document

NO_MOBILE = "0000000000"   # when the number is not known: the field is mandatory


class BusinessContacts(Document):
	def validate(self):
		self.check_mobile_number()

	def check_mobile_number(self):
		"""Mobile No holds one number, digits only. The field stays Data: an Int can't hold 10 digits and drops a zero in
		front. An older record is checked only when its number is changed."""
		if not self.is_new() and not self.has_value_changed("mobile_number"):
			return
		typed = (self.mobile_number or "").strip()
		if not typed:
			return   # mandatory: Frappe's own message
		digits = re.sub(r"[\s+().-]", "", typed)
		if self.flags.from_lead:   # Lead → Business Contact: an unclear number of the Lead must not stop it
			self.mobile_number = re.sub(r"[^0-9]", "", typed) or NO_MOBILE
			return
		if not re.fullmatch(r"[0-9]{10,15}", digits):
			frappe.throw(_("Mobile No {0} is not a phone number. Enter one number, 10 to 15 digits, without letters. A second number goes to Alternative Mobile No, an email to Email ID. If the number is not known, enter {1}.").format(
				frappe.bold(frappe.utils.escape_html(typed)), frappe.bold(NO_MOBILE)), title=_("Check the Mobile No"))
		self.mobile_number = digits

	def before_save(self):
		if not self.is_new():
			old_status = frappe.db.get_value("Business Contacts", self.name, "status")
			if old_status and old_status != self.status:
				reason = self.get("status_change_reason") or self.flags.status_change_reason
				if not reason:
					if self.status == "Converted to Lead":
						reason = "Converted to Lead"
					elif self.status == "Existing Customer":
						reason = "Converted to Customer"
					else:
						reason = f"Status changed to {self.status}"
				
				updated_at = None
				if self.status == "Converted to Lead" and self.lead_id:
					updated_at = frappe.db.get_value("Lead", self.lead_id, "creation")
				
				if not updated_at:
					updated_at = frappe.utils.now_datetime()

				self.append("contact_status_change_history", {
					"old_status": old_status,
					"new_status": self.status,
					"changed_by": frappe.session.user or "Administrator",
					"updated_at": updated_at,
					"reason": reason
				})

	def after_insert(self):
		# Record the initial status (always "Open" at creation) as the first history entry.
		# This is done via a direct DB insert so it works even when the document was
		# created programmatically (e.g., convert_lead_to_business_contact).
		lead_creation_date = None
		if self.lead_id:
			lead_creation_date = frappe.db.get_value("Lead", self.lead_id, "creation")
		
		history_date = lead_creation_date or frappe.utils.now_datetime()

		self._insert_history_row(
			old_status="—",
			new_status="Open",
			reason="Business Contact created",
			updated_at=history_date
		)
		# If the document was inserted with a status other than "Open" (e.g.,
		# "Converted to Lead" when converting a Lead that already has a Quotation),
		# also record that immediate transition.
		if self.status and self.status != "Open":
			reason_map = {
				"Converted to Lead": "Converted to Lead at creation",
				"Existing Customer": "Converted to Customer at creation",
			}
			self._insert_history_row(
				old_status="Open",
				new_status=self.status,
				reason=reason_map.get(self.status, f"Status set to {self.status} at creation"),
				updated_at=history_date
			)

	def _insert_history_row(self, old_status, new_status, reason, updated_at=None):
		"""Directly insert one row into the Lead Status Change History child table."""
		if not updated_at:
			updated_at = frappe.utils.now_datetime()
		try:
			frappe.db.sql("""
				INSERT INTO `tabLead Status Change History`
					(name, parent, parenttype, parentfield, idx,
					 old_status, new_status, changed_by, updated_at, reason)
				SELECT
					CONCAT('auto-', UUID()),
					%s, 'Business Contacts', 'contact_status_change_history',
					COALESCE((SELECT MAX(idx) FROM `tabLead Status Change History`
						WHERE parent=%s AND parenttype='Business Contacts'
						  AND parentfield='contact_status_change_history'), 0) + 1,
					%s, %s, %s, %s, %s
			""", (self.name, self.name, old_status, new_status,
					 frappe.session.user or "Administrator",
					 updated_at, reason))
			frappe.db.commit()
		except Exception:
			pass  # Never block the main save

	def on_update(self):
		# 1. Management of Read/Write permissions
		if self.assign_to:
			from erp_dacsinc_custom.order_flow_api import add_docshare
			add_docshare("Business Contacts", self.name, self.assign_to, read=1, write=1, share=1, notify=0)
			
			# Ensure the Owner (creator) or anyone else only has READ access, not write
			# We fetch all current shares for this document
			shares = frappe.get_all("DocShare", filters={
				"share_doctype": "Business Contacts",
				"share_name": self.name
			}, fields=["user", "name"])

			for s in shares:
				# If the shared user is NOT the current assigned user, downgrade to Read Only
				if s.user != self.assign_to:
					frappe.db.set_value("DocShare", s.name, "write", 0)


# import frappe
# from frappe import _

# @frappe.whitelist()
# def make_lead_from_contact(source_name):
#     # Fetch the Business Contact document
#     doc = frappe.get_doc("Business Contacts", source_name)

#     if doc.status == "Converted":
#         frappe.throw(_("This Business Contact is already converted to Lead {0}").format(doc.lead_id))

#     # 1. Create the Lead Document
#     lead = frappe.get_doc({
#         "doctype": "Lead",
#         "first_name": doc.contact_name,
#         "mobile_no": doc.mobile_number,
#         "source": doc.source,
#         "custom_lead_description": doc.details,
#         "industry": doc.industry,
#         "job_title": doc.job_title,
#         "custom_address": doc.address,
#         "country": doc.country,
#         "custom_custom_state": doc.state,
#         "custom_custom_city": doc.city,
#         "custom_business_contacts": doc.name  # Link back to BC
#     })
    
#     # Optional: Inherit company if needed
#     # if doc.company:
#     #     lead.company = doc.company
        
#     lead.insert(ignore_permissions=True)

#     # 2. Update Business Contact status and Lead ID
#     doc.status = "Converted to Lead"
#     doc.lead_id = lead.name
#     doc.save(ignore_permissions=True)

#     return lead.name




@frappe.whitelist()
def make_lead_from_contact(source_name, expected_revenue, expected_closure_date):
    # Fetch the Business Contact document
    doc = frappe.get_doc("Business Contacts", source_name)

    if doc.status == "Converted to Lead":
        frappe.throw(_("This Business Contact is already converted to Lead {0}").format(doc.lead_id))

    # 1. Create the Lead Document
    lead = frappe.get_doc({
        "doctype": "Lead",
        "first_name": doc.contact_name,
        "mobile_no": doc.mobile_number,
        "source": doc.source,
        "custom_lead_description": doc.details,
        "industry": doc.industry,
        "job_title": doc.job_title,
        "custom_address": doc.address,
        "country": doc.country,
        "email_id": doc.email_id,
        "lead_owner": doc.assign_to,
        # IMPORTANT: Ensure these attribute names match your Business Contacts field names exactly
        "custom_custom_state": doc.state, 
        "custom_custom_city": doc.city,
        "custom_business_contacts": doc.name,
        "custom_sub_source": doc.sub_source,
        "company_name" : doc.organization_name,
        "custom_number_of_employee": doc.number_of_employee,
        "custom_expected_revenue": expected_revenue,
        "custom_expected_closure_date": expected_closure_date
    })
    
    lead.insert(ignore_permissions=True)

    # 2. Update Business Contact status
    doc.status = "Converted to Lead"
    doc.lead_id = lead.name
    doc.save(ignore_permissions=True)

    return lead.name