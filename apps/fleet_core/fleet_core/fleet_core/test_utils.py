"""Test-only helper utilities for Fleet Core."""

import uuid

import frappe
from frappe.utils import add_days, today


def unique_code(prefix: str = "TST", length: int = 6) -> str:
	"""Generate a unique uppercase identifier for isolated test records."""
	token = uuid.uuid4().hex[:length].upper()
	return f"{prefix}{token}" if prefix else token


def create_test_vehicle(insert: bool = True, **overrides):
	"""Create and optionally insert a valid Vehicle test record."""
	vehicle_number = overrides.pop("vehicle_number", f"TN 01 {unique_code('V', 4)}")
	doc = frappe.get_doc(
		{
			"doctype": "Vehicle",
			"vehicle_number": vehicle_number,
			"vehicle_name": overrides.pop("vehicle_name", f"Test Vehicle {unique_code('', 4)}"),
			"vehicle_type": overrides.pop("vehicle_type", "Car"),
			"registration_date": overrides.pop("registration_date", add_days(today(), -365)),
			"vehicle_capacity": overrides.pop("vehicle_capacity", 4.0),
			"rate_per_km": overrides.pop("rate_per_km", 20.0),
			"current_odometer": overrides.pop("current_odometer", 1000.0),
			"status": overrides.pop("status", "Available"),
			"description": overrides.pop("description", "Automated test vehicle"),
			**overrides,
		}
	)
	if insert:
		doc.insert()
	return doc


def create_test_driver(insert: bool = True, **overrides):
	"""Create and optionally insert a valid Driver test record."""
	driver_id = overrides.pop("driver_id", unique_code("DRV", 6))
	licence_number = overrides.pop("licence_number", unique_code("LIC", 8))
	doc = frappe.get_doc(
		{
			"doctype": "Driver",
			"driver_id": driver_id,
			"driver_name": overrides.pop("driver_name", f"Test Driver {unique_code('', 4)}"),
			"phone_number": overrides.pop("phone_number", "9876543210"),
			"email": overrides.pop("email", f"{driver_id.lower()}@example.com"),
			"licence_number": licence_number,
			"licence_expiry_date": overrides.pop("licence_expiry_date", add_days(today(), 365)),
			"experience": overrides.pop("experience", 3.0),
			"joining_date": overrides.pop("joining_date", add_days(today(), -180)),
			"status": overrides.pop("status", "Available"),
			**overrides,
		}
	)
	if insert:
		doc.insert()
	return doc


def create_test_user(roles: list[str] | None = None, email: str | None = None):
	"""Create a temporary Frappe User with the given roles for permission tests."""
	user_email = email or f"test_{unique_code('', 8).lower()}@example.com"
	if frappe.db.exists("User", user_email):
		return frappe.get_doc("User", user_email)

	role_rows = [{"role": r} for r in (roles or ["Desk User"])]
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": user_email,
			"first_name": "Test",
			"last_name": "User",
			"enabled": 1,
			"send_welcome_email": 0,
			"roles": role_rows,
		}
	)
	user.insert(ignore_permissions=True)
	return user
