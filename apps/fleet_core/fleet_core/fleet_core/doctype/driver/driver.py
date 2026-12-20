import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, today, validate_email_address

ALLOWED_DRIVER_STATUSES = ("Available", "On Trip", "Inactive")
PHONE_PATTERN = re.compile(r"^\+?\d{10,15}$")


def normalize_identifier(value: str | None) -> str:
	"""Strip extra whitespace and convert an identifier to uppercase."""
	return " ".join((value or "").strip().split()).upper()


def is_licence_expired(licence_expiry_date, reference_date=None) -> bool:
	"""Return True if the driving licence has expired relative to reference_date (default today)."""
	if not licence_expiry_date:
		return True
	ref = getdate(reference_date) if reference_date else getdate(today())
	return getdate(licence_expiry_date) < ref


class Driver(Document):
	def before_naming(self):
		self.driver_id = normalize_identifier(self.driver_id)

	def before_validate(self):
		self.driver_id = normalize_identifier(self.driver_id)
		self.driver_name = (self.driver_name or "").strip()
		self.licence_number = normalize_identifier(self.licence_number)
		self.phone_number = re.sub(r"[\s\-()]+", "", (self.phone_number or "").strip())
		if self.email:
			self.email = self.email.strip()
		if not self.status:
			self.status = "Available"

	def validate(self):
		self.validate_mandatory_fields()
		self.validate_duplicates()
		self.validate_phone_number()
		self.validate_email()
		self.validate_experience_and_dates()
		self.validate_status()

	def on_trash(self):
		if self.status == "On Trip":
			frappe.throw(_("Cannot delete Driver {0} because they are currently On Trip.").format(self.name))

		if frappe.db.exists("DocType", "Trip Assignment"):
			existing = frappe.db.exists("Trip Assignment", {"driver": self.name})
			if existing:
				frappe.throw(
					_("Cannot delete Driver {0} because they are associated with Trip Assignment {1}.").format(
						self.name, existing
					)
				)

	def validate_mandatory_fields(self):
		if not self.driver_id:
			frappe.throw(_("Driver ID is required."))
		if not self.driver_name:
			frappe.throw(_("Driver Name is required."))
		if not self.phone_number:
			frappe.throw(_("Phone Number is required."))
		if not self.licence_number:
			frappe.throw(_("Licence Number is required."))
		if not self.licence_expiry_date:
			frappe.throw(_("Licence Expiry Date is required."))
		if not self.joining_date:
			frappe.throw(_("Joining Date is required."))

	def validate_duplicates(self):
		dup_id = frappe.db.sql(
			"""
			SELECT name FROM `tabDriver`
			WHERE UPPER(TRIM(driver_id)) = %s AND name != %s
			LIMIT 1
			""",
			(self.driver_id, self.name or ""),
		)
		if dup_id:
			frappe.throw(_("Driver ID {0} already exists.").format(self.driver_id))

		dup_licence = frappe.db.sql(
			"""
			SELECT name FROM `tabDriver`
			WHERE UPPER(TRIM(licence_number)) = %s AND name != %s
			LIMIT 1
			""",
			(self.licence_number, self.name or ""),
		)
		if dup_licence:
			frappe.throw(_("Licence Number {0} already exists.").format(self.licence_number))

	def validate_phone_number(self):
		if not PHONE_PATTERN.match(self.phone_number or ""):
			frappe.throw(_("Phone Number must contain 10 to 15 digits (optional leading +)."))

	def validate_email(self):
		if self.email:
			validate_email_address(self.email, throw=True)

	def validate_experience_and_dates(self):
		if flt(self.experience) < 0:
			frappe.throw(_("Experience cannot be negative."))
		if getdate(self.joining_date) > getdate(today()):
			frappe.throw(_("Joining Date cannot be in the future."))

	def validate_status(self):
		if self.status not in ALLOWED_DRIVER_STATUSES:
			frappe.throw(_("Invalid Driver Status: {0}").format(self.status))

		if self.is_new():
			if self.status == "On Trip" and not self.flags.get("allow_trip_status_change"):
				frappe.throw(_("New drivers cannot be created directly with status 'On Trip'."))
			return

		previous_status = frappe.db.get_value("Driver", self.name, "status")
		if previous_status == self.status:
			return

		allow_trip_change = bool(self.flags.get("allow_trip_status_change"))
		if (self.status == "On Trip" or previous_status == "On Trip") and not allow_trip_change:
			frappe.throw(
				_("Driver status cannot be manually changed to or from 'On Trip'. It is managed by Trip lifecycle.")
			)


@frappe.whitelist()
def set_driver_status(driver_name: str, status: str) -> str:
	"""Activate or deactivate a driver (Available / Inactive) with permission checks."""
	if status not in ("Available", "Inactive"):
		frappe.throw(_("Status can only be changed to Available or Inactive."))

	doc = frappe.get_doc("Driver", driver_name)
	if not frappe.has_permission("Driver", "write", doc):
		frappe.throw(_("You do not have permission to update this Driver."), frappe.PermissionError)

	if doc.status == "On Trip":
		frappe.throw(_("Cannot change status while Driver is On Trip."))

	doc.status = status
	doc.save()
	return doc.status
