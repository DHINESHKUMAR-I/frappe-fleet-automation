import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_datetime, now_datetime

from fleet_core.fleet_core.doctype.driver.driver import is_licence_expired
from fleet_core.utils import (
	increment_vehicle_odometer,
	update_driver_status,
	update_vehicle_status,
)

ALLOWED_TRIP_TRANSITIONS = {
	"Draft": ("Draft", "Scheduled", "Cancelled"),
	"Scheduled": ("Scheduled", "In Progress", "Cancelled"),
	"In Progress": ("In Progress", "Completed"),
	"Completed": ("Completed",),
	"Cancelled": ("Cancelled",),
}


def calculate_trip_amount(distance: float, rate_per_km: float) -> float:
	"""Pure calculation helper for trip amount = distance * rate_per_km."""
	return flt(flt(distance) * flt(rate_per_km), 2)


def validate_trip_status_transition(current_status: str, new_status: str) -> None:
	"""Validate whether a trip status transition is permitted."""
	allowed = ALLOWED_TRIP_TRANSITIONS.get(current_status, ())
	if new_status not in allowed:
		frappe.throw(
			_("Invalid Trip status transition from {0} to {1}.").format(current_status, new_status)
		)


class Trip(Document):
	def before_validate(self):
		self.customer_name = (self.customer_name or "").strip()
		self.source = (self.source or "").strip()
		self.destination = (self.destination or "").strip()
		if not self.status:
			self.status = "Draft"

	def validate(self):
		self.validate_immutable_terminal_state()
		self.validate_mandatory_fields()
		self.validate_route()
		self.validate_distances()
		self.validate_schedule()
		self.validate_status_transition()
		self.recalculate_estimated_amount()

	def on_trash(self):
		if self.status in ("Scheduled", "In Progress"):
			frappe.throw(_("Cannot delete Trip {0} while its status is {1}.").format(self.name, self.status))

		if frappe.db.exists("DocType", "Trip Invoice"):
			invoice = frappe.db.exists("Trip Invoice", {"trip": self.name})
			if invoice:
				frappe.throw(
					_("Cannot delete Trip {0} because it is linked to Trip Invoice {1}.").format(
						self.name, invoice
					)
				)

		active_assignment = frappe.db.exists(
			"Trip Assignment",
			{"trip": self.name, "assignment_status": ("in", ["Assigned", "Active"])},
		)
		if active_assignment:
			frappe.throw(
				_("Cannot delete Trip {0} because it has an active Trip Assignment {1}.").format(
					self.name, active_assignment
				)
			)

	def validate_immutable_terminal_state(self):
		if self.is_new():
			return
		prev_status = frappe.db.get_value("Trip", self.name, "status")
		if prev_status in ("Completed", "Cancelled") and not self.flags.get("allow_lifecycle_update"):
			frappe.throw(_("Cannot modify a {0} Trip.").format(prev_status))

	def validate_mandatory_fields(self):
		if not self.customer_name:
			frappe.throw(_("Customer Name is required."))
		if not self.source:
			frappe.throw(_("Source is required."))
		if not self.destination:
			frappe.throw(_("Destination is required."))
		if not self.scheduled_start or not self.scheduled_end:
			frappe.throw(_("Scheduled Start and Scheduled End are required."))

	def validate_route(self):
		if self.source.lower() == self.destination.lower():
			frappe.throw(_("Source and Destination cannot be the same."))

	def validate_distances(self):
		if flt(self.planned_distance) <= 0:
			frappe.throw(_("Planned Distance must be greater than zero."))
		if flt(self.actual_distance) < 0:
			frappe.throw(_("Actual Distance cannot be negative."))

	def validate_schedule(self):
		if get_datetime(self.scheduled_end) <= get_datetime(self.scheduled_start):
			frappe.throw(_("Scheduled End must be after Scheduled Start."))

	def validate_status_transition(self):
		if self.is_new():
			if self.status != "Draft":
				frappe.throw(_("New Trips must start in Draft status."))
			return

		prev_status = frappe.db.get_value("Trip", self.name, "status")
		if prev_status != self.status:
			validate_trip_status_transition(prev_status, self.status)
			if not self.flags.get("allow_lifecycle_update"):
				frappe.throw(_("Trip status transitions must be performed through Trip actions."))

	def recalculate_estimated_amount(self):
		if self.status in ("Draft", "Scheduled") and not self.is_new():
			rate = frappe.db.get_value(
				"Trip Assignment",
				{"trip": self.name, "assignment_status": ("in", ["Assigned", "Active"])},
				"vehicle_rate",
			)
			if rate is not None:
				self.estimated_amount = calculate_trip_amount(self.planned_distance, rate)


def _get_valid_assignment(trip_name: str, expected_status: str):
	assignment_name = frappe.db.get_value(
		"Trip Assignment",
		{"trip": trip_name, "assignment_status": expected_status},
		"name",
	)
	if not assignment_name:
		frappe.throw(
			_("Trip {0} does not have a valid Trip Assignment in '{1}' status.").format(
				trip_name, expected_status
			)
		)
	return frappe.get_doc("Trip Assignment", assignment_name)


def _validate_resources_for_trip(vehicle_name: str, driver_name: str):
	vehicle = frappe.db.sql(
		"SELECT name, status FROM `tabVehicle` WHERE name = %s FOR UPDATE",
		(vehicle_name,),
		as_dict=True,
	)
	if not vehicle:
		frappe.throw(_("Assigned Vehicle {0} does not exist.").format(vehicle_name))
	if vehicle[0].status != "Available":
		frappe.throw(_("Vehicle {0} is not Available (current status: {1}).").format(vehicle_name, vehicle[0].status))

	driver = frappe.db.sql(
		"SELECT name, status, licence_expiry_date FROM `tabDriver` WHERE name = %s FOR UPDATE",
		(driver_name,),
		as_dict=True,
	)
	if not driver:
		frappe.throw(_("Assigned Driver {0} does not exist.").format(driver_name))
	if driver[0].status != "Available":
		frappe.throw(_("Driver {0} is not Available (current status: {1}).").format(driver_name, driver[0].status))
	if is_licence_expired(driver[0].licence_expiry_date):
		frappe.throw(_("Driver {0} has an expired driving licence.").format(driver_name))


@frappe.whitelist()
def schedule_trip(trip_name: str) -> str:
	"""Transition Trip from Draft to Scheduled after validating assignment and overlaps."""
	trip = frappe.get_doc("Trip", trip_name)
	if not frappe.has_permission("Trip", "write", trip):
		frappe.throw(_("You do not have permission to schedule this Trip."), frappe.PermissionError)

	validate_trip_status_transition(trip.status, "Scheduled")
	assignment = _get_valid_assignment(trip.name, "Assigned")
	assignment.validate_overlaps()
	_validate_resources_for_trip(assignment.vehicle, assignment.driver)

	trip.flags.allow_lifecycle_update = True
	trip.status = "Scheduled"
	trip.estimated_amount = calculate_trip_amount(trip.planned_distance, assignment.vehicle_rate)
	trip.save()
	return trip.status


@frappe.whitelist()
def start_trip(trip_name: str) -> str:
	"""Transition Trip from Scheduled to In Progress, locking resources."""
	locked = frappe.db.sql("SELECT name, status FROM `tabTrip` WHERE name = %s FOR UPDATE", (trip_name,), as_dict=True)
	if not locked:
		frappe.throw(_("Trip {0} not found.").format(trip_name))

	trip = frappe.get_doc("Trip", trip_name)
	if not frappe.has_permission("Trip", "write", trip):
		frappe.throw(_("You do not have permission to start this Trip."), frappe.PermissionError)

	validate_trip_status_transition(trip.status, "In Progress")
	assignment = _get_valid_assignment(trip.name, "Assigned")
	assignment.validate_overlaps()
	_validate_resources_for_trip(assignment.vehicle, assignment.driver)

	update_vehicle_status(assignment.vehicle, "In Trip")
	update_driver_status(assignment.driver, "On Trip")

	assignment.flags.allow_lifecycle_update = True
	assignment.assignment_status = "Active"
	assignment.save()

	trip.flags.allow_lifecycle_update = True
	trip.status = "In Progress"
	trip.actual_start = now_datetime()
	trip.save()
	return trip.status


@frappe.whitelist()
def complete_trip(trip_name: str, actual_distance: float | None = None) -> str:
	"""Transition Trip from In Progress to Completed, release resources, and update odometer once."""
	locked = frappe.db.sql("SELECT name, status FROM `tabTrip` WHERE name = %s FOR UPDATE", (trip_name,), as_dict=True)
	if not locked:
		frappe.throw(_("Trip {0} not found.").format(trip_name))

	trip = frappe.get_doc("Trip", trip_name)
	if not frappe.has_permission("Trip", "write", trip):
		frappe.throw(_("You do not have permission to complete this Trip."), frappe.PermissionError)

	validate_trip_status_transition(trip.status, "Completed")

	if actual_distance is not None:
		trip.actual_distance = flt(actual_distance)

	if flt(trip.actual_distance) <= 0:
		frappe.throw(_("Actual Distance must be greater than zero before completing the Trip."))

	assignment = _get_valid_assignment(trip.name, "Active")

	trip.flags.allow_lifecycle_update = True
	trip.status = "Completed"
	trip.actual_end = now_datetime()
	trip.final_trip_amount = calculate_trip_amount(trip.actual_distance, assignment.vehicle_rate)
	trip.save()

	assignment.flags.allow_lifecycle_update = True
	assignment.assignment_status = "Released"
	assignment.save()

	increment_vehicle_odometer(assignment.vehicle, trip.actual_distance)
	update_vehicle_status(assignment.vehicle, "Available")
	update_driver_status(assignment.driver, "Available")
	return trip.status


@frappe.whitelist()
def cancel_trip(trip_name: str) -> str:
	"""Cancel a Draft or Scheduled Trip and release any Assigned Trip Assignment."""
	trip = frappe.get_doc("Trip", trip_name)
	if not frappe.has_permission("Trip", "write", trip):
		frappe.throw(_("You do not have permission to cancel this Trip."), frappe.PermissionError)

	validate_trip_status_transition(trip.status, "Cancelled")

	assignments = frappe.get_all(
		"Trip Assignment",
		filters={"trip": trip.name, "assignment_status": "Assigned"},
		pluck="name",
	)
	for assignment_name in assignments:
		assignment = frappe.get_doc("Trip Assignment", assignment_name)
		assignment.flags.allow_lifecycle_update = True
		assignment.assignment_status = "Cancelled"
		assignment.save()

	trip.flags.allow_lifecycle_update = True
	trip.status = "Cancelled"
	trip.save()
	return trip.status
