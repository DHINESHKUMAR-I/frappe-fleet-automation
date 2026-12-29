import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, today

ALLOWED_VEHICLE_STATUSES = ("Available", "In Trip", "Maintenance", "Inactive")


def normalize_vehicle_number(vehicle_number: str | None) -> str:
	"""Strip extra whitespace and convert vehicle number to uppercase."""
	return " ".join((vehicle_number or "").strip().split()).upper()


class Vehicle(Document):
	def before_naming(self):
		self.vehicle_number = normalize_vehicle_number(self.vehicle_number)

	def before_validate(self):
		self.vehicle_number = normalize_vehicle_number(self.vehicle_number)
		self.vehicle_name = (self.vehicle_name or "").strip()
		if not self.status:
			self.status = "Available"

	def validate(self):
		self.validate_mandatory_fields()
		self.validate_duplicate_vehicle_number()
		self.validate_numeric_fields()
		self.validate_registration_date()
		self.validate_status()

	def on_trash(self):
		if self.status == "In Trip":
			frappe.throw(_("Cannot delete Vehicle {0} because it is currently In Trip.").format(self.name))

		if frappe.db.exists("DocType", "Trip Assignment"):
			active_or_existing = frappe.db.exists("Trip Assignment", {"vehicle": self.name})
			if active_or_existing:
				frappe.throw(
					_("Cannot delete Vehicle {0} because it is associated with Trip Assignment {1}.").format(
						self.name, active_or_existing
					)
				)

	def validate_mandatory_fields(self):
		if not self.vehicle_number:
			frappe.throw(_("Vehicle Number is required."))
		if not self.vehicle_name:
			frappe.throw(_("Vehicle Name is required."))
		if not self.vehicle_type:
			frappe.throw(_("Vehicle Type is required."))
		if not self.registration_date:
			frappe.throw(_("Registration Date is required."))

	def validate_duplicate_vehicle_number(self):
		existing = frappe.db.sql(
			"""
			SELECT name FROM `tabVehicle`
			WHERE UPPER(TRIM(vehicle_number)) = %s AND name != %s
			LIMIT 1
			""",
			(self.vehicle_number, self.name or ""),
		)
		if existing:
			frappe.throw(_("Vehicle Number {0} already exists.").format(self.vehicle_number))

	def validate_numeric_fields(self):
		if flt(self.vehicle_capacity) <= 0:
			frappe.throw(_("Vehicle Capacity must be greater than zero."))
		if flt(self.rate_per_km) <= 0:
			frappe.throw(_("Rate Per KM must be greater than zero."))
		if flt(self.current_odometer) < 0:
			frappe.throw(_("Current Odometer cannot be negative."))

	def validate_registration_date(self):
		if getdate(self.registration_date) > getdate(today()):
			frappe.throw(_("Registration Date cannot be in the future."))

	def validate_status(self):
		if self.status not in ALLOWED_VEHICLE_STATUSES:
			frappe.throw(_("Invalid Vehicle Status: {0}").format(self.status))

		if self.is_new():
			if self.status == "In Trip" and not self.flags.get("allow_trip_status_change"):
				frappe.throw(_("New vehicles cannot be created directly with status 'In Trip'."))
			return

		previous_status = frappe.db.get_value("Vehicle", self.name, "status")
		
		if previous_status == self.status:
			return

		allow_trip_change = bool(self.flags.get("allow_trip_status_change"))
		if (self.status == "In Trip" or previous_status == "In Trip") and not allow_trip_change:
			frappe.throw(
				_("Vehicle status cannot be manually changed to or from 'In Trip'. It is managed by Trip lifecycle.")
			)


@frappe.whitelist()
def set_vehicle_status(vehicle_name: str, status: str) -> str:
	"""Update vehicle operational status (Available, Maintenance, Inactive) with permission checks."""
	if status not in ("Available", "Maintenance", "Inactive"):
		frappe.throw(_("Status can only be changed to Available, Maintenance, or Inactive."))

	doc = frappe.get_doc("Vehicle", vehicle_name)
	if not frappe.has_permission("Vehicle", "write", doc):
		frappe.throw(_("You do not have permission to update this Vehicle."), frappe.PermissionError)

	if doc.status == "In Trip":
		frappe.throw(_("Cannot change status while Vehicle is In Trip."))

	doc.status = status
	doc.save()
	return doc.status
