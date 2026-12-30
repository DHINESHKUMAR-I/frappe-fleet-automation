import frappe
from frappe import _
from frappe.utils import flt

from fleet_core.fleet_core.doctype.driver.driver import is_licence_expired


def get_vehicle_details(vehicle_name: str):
	return frappe.get_doc("Vehicle", vehicle_name)


def get_driver_details(driver_name: str):
	return frappe.get_doc("Driver", driver_name)


def is_vehicle_available(vehicle_name: str) -> bool:
	status = frappe.db.get_value("Vehicle", vehicle_name, "status")
	return status == "Available"


def is_driver_available(driver_name: str) -> bool:
	row = frappe.db.get_value("Driver", driver_name, ["status", "licence_expiry_date"], as_dict=True)
	if not row:
		return False
	return row.status == "Available" and not is_licence_expired(row.licence_expiry_date)


def update_vehicle_status(vehicle_name: str, status: str) -> str:
	vehicle = frappe.get_doc("Vehicle", vehicle_name)
	vehicle.flags.allow_trip_status_change = True
	vehicle.status = status
	vehicle.save()
	return vehicle.status


def update_driver_status(driver_name: str, status: str) -> str:
	driver = frappe.get_doc("Driver", driver_name)
	driver.flags.allow_trip_status_change = True
	driver.status = status
	driver.save()
	return driver.status


def increment_vehicle_odometer(vehicle_name: str, distance: float) -> float:
	"""Add completed trip distance to the vehicle's current odometer."""
	dist = flt(distance)
	if dist < 0:
		frappe.throw(_("Distance to add to odometer cannot be negative."))
	vehicle = frappe.get_doc("Vehicle", vehicle_name)
	vehicle.flags.allow_trip_status_change = True
	vehicle.current_odometer = flt(vehicle.current_odometer) + dist
	vehicle.save()
	return vehicle.current_odometer
# Verify Fleet Core pre-push testing
