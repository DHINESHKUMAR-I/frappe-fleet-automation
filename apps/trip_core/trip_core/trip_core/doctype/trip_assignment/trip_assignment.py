import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

from fleet_core.fleet_core.doctype.driver.driver import is_licence_expired
from trip_core.trip_core.doctype.trip.trip import calculate_trip_amount


class TripAssignment(Document):
	def before_insert(self):
		if not self.assigned_date:
			self.assigned_date = now_datetime()
		if not self.assignment_status:
			self.assignment_status = "Assigned"

	def validate(self):
		self.validate_immutable_state()
		self.validate_trip_eligibility()
		self.validate_single_active_assignment_for_trip()
		self.validate_and_lock_resources()
		self.validate_overlaps()

	def after_insert(self):
		self.sync_trip_estimated_amount()

	def on_update(self):
		if self.assignment_status == "Assigned":
			self.sync_trip_estimated_amount()

	def on_trash(self):
		if self.assignment_status == "Active":
			frappe.throw(_("Cannot delete an Active Trip Assignment ({0}).").format(self.name))
		if self.assignment_status == "Released":
			frappe.throw(_("Cannot delete a Released Trip Assignment ({0}).").format(self.name))

	def validate_immutable_state(self):
		if self.is_new():
			return
		prev_status = frappe.db.get_value("Trip Assignment", self.name, "assignment_status")
		if prev_status in ("Active", "Released", "Cancelled") and not self.flags.get("allow_lifecycle_update"):
			frappe.throw(
				_("Cannot modify Trip Assignment {0} while its status is {1}.").format(
					self.name, prev_status
				)
			)

	def validate_trip_eligibility(self):
		trip = frappe.db.get_value("Trip", self.trip, ["status", "planned_distance"], as_dict=True)
		if not trip:
			frappe.throw(_("Trip {0} does not exist.").format(self.trip))

		if self.assignment_status == "Assigned" and trip.status not in ("Draft", "Scheduled"):
			frappe.throw(
				_("Cannot assign resources to Trip {0} because its status is {1}.").format(
					self.trip, trip.status
				)
			)

	def validate_single_active_assignment_for_trip(self):
		if self.assignment_status not in ("Assigned", "Active"):
			return
		existing = frappe.db.exists(
			"Trip Assignment",
			{
				"trip": self.trip,
				"assignment_status": ("in", ["Assigned", "Active"]),
				"name": ("!=", self.name or ""),
			},
		)
		if existing:
			frappe.throw(
				_("Trip {0} already has an active/assigned Trip Assignment ({1}).").format(
					self.trip, existing
				)
			)

	def validate_and_lock_resources(self):
		if self.assignment_status not in ("Assigned", "Active") or self.flags.get("allow_lifecycle_update"):
			return

		vehicle_rows = frappe.db.sql(
			"SELECT name, status, rate_per_km FROM `tabVehicle` WHERE name = %s FOR UPDATE",
			(self.vehicle,),
			as_dict=True,
		)
		if not vehicle_rows:
			frappe.throw(_("Vehicle {0} does not exist.").format(self.vehicle))

		vehicle = vehicle_rows[0]
		if vehicle.status != "Available":
			frappe.throw(
				_("Vehicle {0} is not Available (current status: {1}).").format(
					self.vehicle, vehicle.status
				)
			)

		driver_rows = frappe.db.sql(
			"SELECT name, status, licence_expiry_date FROM `tabDriver` WHERE name = %s FOR UPDATE",
			(self.driver,),
			as_dict=True,
		)
		if not driver_rows:
			frappe.throw(_("Driver {0} does not exist.").format(self.driver))

		driver = driver_rows[0]
		if driver.status != "Available":
			frappe.throw(
				_("Driver {0} is not Available (current status: {1}).").format(
					self.driver, driver.status
				)
			)

		if is_licence_expired(driver.licence_expiry_date):
			frappe.throw(
				_("Driver {0} cannot be assigned because their driving licence expired on {1}.").format(
					self.driver, driver.licence_expiry_date
				)
			)

		# Store historical snapshot of vehicle rate
		self.vehicle_rate = flt(vehicle.rate_per_km, 2)

	def validate_overlaps(self):
		if self.assignment_status not in ("Assigned", "Active"):
			return

		trip_times = frappe.db.get_value(
			"Trip", self.trip, ["scheduled_start", "scheduled_end"], as_dict=True
		)
		if not trip_times or not trip_times.scheduled_start or not trip_times.scheduled_end:
			return

		overlapping_vehicle = frappe.db.sql(
			"""
			SELECT ta.name, ta.trip
			FROM `tabTrip Assignment` ta
			INNER JOIN `tabTrip` t ON t.name = ta.trip
			WHERE ta.vehicle = %s
				AND ta.assignment_status IN ('Assigned', 'Active')
				AND ta.name != %s
				AND t.scheduled_start < %s
				AND t.scheduled_end > %s
			LIMIT 1
			FOR UPDATE
			""",
			(self.vehicle, self.name or "", trip_times.scheduled_end, trip_times.scheduled_start),
			as_dict=True,
		)
		if overlapping_vehicle:
			frappe.throw(
				_("Vehicle {0} has an overlapping assignment ({1}) for Trip {2}.").format(
					self.vehicle, overlapping_vehicle[0].name, overlapping_vehicle[0].trip
				)
			)

		overlapping_driver = frappe.db.sql(
			"""
			SELECT ta.name, ta.trip
			FROM `tabTrip Assignment` ta
			INNER JOIN `tabTrip` t ON t.name = ta.trip
			WHERE ta.driver = %s
				AND ta.assignment_status IN ('Assigned', 'Active')
				AND ta.name != %s
				AND t.scheduled_start < %s
				AND t.scheduled_end > %s
			LIMIT 1
			FOR UPDATE
			""",
			(self.driver, self.name or "", trip_times.scheduled_end, trip_times.scheduled_start),
			as_dict=True,
		)
		if overlapping_driver:
			frappe.throw(
				_("Driver {0} has an overlapping assignment ({1}) for Trip {2}.").format(
					self.driver, overlapping_driver[0].name, overlapping_driver[0].trip
				)
			)

	def sync_trip_estimated_amount(self):
		planned_distance = frappe.db.get_value("Trip", self.trip, "planned_distance")
		if planned_distance is not None:
			estimated = calculate_trip_amount(planned_distance, self.vehicle_rate)
			frappe.db.set_value("Trip", self.trip, "estimated_amount", estimated, update_modified=False)
