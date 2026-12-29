# Copyright (c) 2026, Dhinesh and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_days, today

from fleet_core.fleet_core.doctype.vehicle.vehicle import (
	normalize_vehicle_number,
	set_vehicle_status,
)
from fleet_core.fleet_core.test_utils import (
	create_test_user,
	create_test_vehicle,
	unique_code,
)
from fleet_core.utils import (
	get_vehicle_details,
	increment_vehicle_odometer,
	is_vehicle_available,
	update_vehicle_status,
)

EXTRA_TEST_RECORD_DEPENDENCIES = []
IGNORE_TEST_RECORD_DEPENDENCIES = []


class UnitTestVehicle(UnitTestCase):
	"""Pure unit tests for Vehicle helper functions."""

	def test_normalize_vehicle_number_uppercase_and_whitespace(self):
		"""Verify normalize_vehicle_number strips, collapses spaces, and uppercases."""
		# Arrange
		raw = "  tn   01  ab  1234  "
		# Act
		result = normalize_vehicle_number(raw)
		# Assert
		self.assertEqual(result, "TN 01 AB 1234")

	def test_normalize_vehicle_number_handles_none_and_empty(self):
		"""Verify normalize_vehicle_number returns empty string for None or whitespace."""
		# Arrange & Act & Assert
		self.assertEqual(normalize_vehicle_number(None), "")
		self.assertEqual(normalize_vehicle_number("   "), "")

class IntegrationTestVehicle(IntegrationTestCase):
	"""Crud, validation, boundary, default, and business logic tests for Vehicle."""



	def test_create_vehicle_successfully(self):
		"""Verify valid Vehicle creation, naming, and persisted fields."""
		# Arrange
		plate = f"  ka 01 {unique_code('V', 4)}  "
		# Act
		vehicle = create_test_vehicle(vehicle_number=plate, vehicle_capacity=6.0, rate_per_km=25.0)
		# Assert
		expected_name = normalize_vehicle_number(plate)
		self.assertEqual(vehicle.name, expected_name)
		self.assertEqual(vehicle.vehicle_number, expected_name)
		self.assertEqual(vehicle.status, "Available")
		self.assertEqual(vehicle.vehicle_capacity, 6.0)
		self.assertEqual(vehicle.rate_per_km, 25.0)

	def test_read_vehicle_and_nonexistent_lookup(self):
		"""Verify retrieving an existing Vehicle and DoesNotExistError for missing one."""
		# Arrange
		vehicle = create_test_vehicle(vehicle_type="Truck")
		# Act
		fetched = get_vehicle_details(vehicle.name)
		# Assert
		self.assertEqual(fetched.name, vehicle.name)
		self.assertEqual(fetched.vehicle_type, "Truck")
		self.assertRaises(frappe.DoesNotExistError, frappe.get_doc, "Vehicle", "NONEXISTENT-VEH-999")

	def test_update_vehicle_details(self):
		"""Verify permitted Vehicle fields can be updated and reloaded."""
		# Arrange
		vehicle = create_test_vehicle(rate_per_km=18.0)
		# Act
		vehicle.rate_per_km = 22.5
		vehicle.vehicle_name = "Updated Fleet Van"
		vehicle.save()
		vehicle.reload()
		# Assert
		self.assertEqual(vehicle.rate_per_km, 22.5)
		self.assertEqual(vehicle.vehicle_name, "Updated Fleet Van")

	def test_delete_eligible_vehicle(self):
		"""Verify an Available Vehicle without linked assignments can be deleted."""
		# Arrange
		vehicle = create_test_vehicle()
		name = vehicle.name
		# Act
		vehicle.delete()
		# Assert
		self.assertFalse(frappe.db.exists("Vehicle", name))

	def test_default_status_and_odometer_when_omitted(self):
		"""Verify Vehicle defaults to status='Available' and current_odometer=0 when omitted."""
		# Arrange
		doc = frappe.get_doc(
			{
				"doctype": "Vehicle",
				"vehicle_number": f"TN 09 {unique_code('D', 4)}",
				"vehicle_name": "Default Check Car",
				"vehicle_type": "Car",
				"registration_date": add_days(today(), -10),
				"vehicle_capacity": 4.0,
				"rate_per_km": 15.0,
			}
		)
		# Act
		doc.insert()
		# Assert
		self.assertEqual(doc.status, "Available")
		self.assertEqual(doc.current_odometer, 0.0)

	def test_missing_mandatory_fields_rejected(self):
		"""Verify missing Vehicle mandatory fields raise ValidationError."""
		# Arrange
		base = {
			"doctype": "Vehicle",
			"vehicle_number": f"TN 02 {unique_code('M', 4)}",
			"vehicle_name": "Mandatory Test",
			"vehicle_type": "Van",
			"registration_date": add_days(today(), -5),
			"vehicle_capacity": 4.0,
			"rate_per_km": 15.0,
		}
		for field in ("vehicle_number", "vehicle_name", "vehicle_type", "registration_date"):
			payload = dict(base)
			payload[field] = "" if field != "registration_date" else None
			doc = frappe.get_doc(payload)
			# Act & Assert
			with self.assertRaises(frappe.ValidationError):
				doc.insert()

	def test_reject_whitespace_only_vehicle_number(self):
		"""Verify whitespace-only vehicle_number is rejected."""
		# Arrange
		doc = create_test_vehicle(insert=False, vehicle_number="   ")
		# Act & Assert
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_reject_duplicate_and_case_insensitive_vehicle_number(self):
		"""Verify duplicate and case/whitespace-variant vehicle numbers are rejected."""
		# Arrange
		raw = f"MH 12 {unique_code('X', 4)}"
		create_test_vehicle(vehicle_number=raw)
		dup = create_test_vehicle(insert=False, vehicle_number=f"  {raw.lower()}  ")
		# Act & Assert
		self.assertRaises((frappe.ValidationError, frappe.DuplicateEntryError), dup.insert)

	def test_reject_invalid_vehicle_type_and_status(self):
		"""Verify invalid vehicle_type and invalid status are rejected."""
		# Arrange
		bad_type = create_test_vehicle(insert=False, vehicle_type="Helicopter")
		bad_status = create_test_vehicle(insert=False, status="Broken")
		# Act & Assert
		self.assertRaises(frappe.ValidationError, bad_type.insert)
		self.assertRaises(frappe.ValidationError, bad_status.insert)

	def test_boundary_capacity_rate_and_odometer(self):
		"""Verify zero/negative capacity, zero/negative rate, and negative odometer are rejected."""
		# Arrange & Act & Assert
		for bad_cap in (0.0, -5.0):
			doc = create_test_vehicle(insert=False, vehicle_capacity=bad_cap)
			self.assertRaises(frappe.ValidationError, doc.insert)

		for bad_rate in (0.0, -10.0):
			doc = create_test_vehicle(insert=False, rate_per_km=bad_rate)
			self.assertRaises(frappe.ValidationError, doc.insert)

		bad_odo = create_test_vehicle(insert=False, current_odometer=-0.01)
		self.assertRaises(frappe.ValidationError, bad_odo.insert)

		zero_odo = create_test_vehicle(current_odometer=0.0)
		self.assertEqual(zero_odo.current_odometer, 0.0)

	def test_reject_future_registration_date_allow_today(self):
		"""Verify future registration_date is rejected while today is permitted."""
		# Arrange
		future_doc = create_test_vehicle(insert=False, registration_date=add_days(today(), 1))
		today_doc = create_test_vehicle(registration_date=today())
		# Act & Assert
		self.assertRaises(frappe.ValidationError, future_doc.insert)
		self.assertEqual(str(today_doc.registration_date), today())

	def test_maintenance_and_activation_via_whitelisted_method(self):
		"""Verify set_vehicle_status transitions Available -> Maintenance -> Inactive -> Available."""
		# Arrange
		vehicle = create_test_vehicle()
		# Act
		set_vehicle_status(vehicle.name, "Maintenance")
		self.assertFalse(is_vehicle_available(vehicle.name))
		set_vehicle_status(vehicle.name, "Inactive")
		self.assertFalse(is_vehicle_available(vehicle.name))
		set_vehicle_status(vehicle.name, "Available")
		# Assert
		self.assertTrue(is_vehicle_available(vehicle.name))

	def test_reject_manual_in_trip_status_change_and_deletion(self):
		"""Verify manual In Trip status changes and deleting an In Trip vehicle are blocked."""
		# Arrange
		new_in_trip = create_test_vehicle(insert=False, status="In Trip")
		self.assertRaises(frappe.ValidationError, new_in_trip.insert)

		vehicle = create_test_vehicle()
		update_vehicle_status(vehicle.name, "In Trip")
		vehicle.reload()
		# Act & Assert: cannot manually revert In Trip or delete In Trip vehicle
		vehicle.status = "Available"
		self.assertRaises(frappe.ValidationError, vehicle.save)
		vehicle.reload()
		self.assertRaises(frappe.ValidationError, vehicle.delete)
		self.assertRaises(frappe.ValidationError, set_vehicle_status, vehicle.name, "Maintenance")

	def test_increment_vehicle_odometer_helper(self):
		"""Verify increment_vehicle_odometer adds distance and rejects negative distance."""
		# Arrange
		vehicle = create_test_vehicle(current_odometer=1000.0)
		# Act
		new_odo = increment_vehicle_odometer(vehicle.name, 330.0)
		# Assert
		self.assertEqual(new_odo, 1330.0)
		self.assertRaises(frappe.ValidationError, increment_vehicle_odometer, vehicle.name, -5.0)


class TestVehiclePermissions(IntegrationTestCase):
	"""Role-based permission tests for Vehicle."""

	def test_non_system_manager_cannot_create_or_update_vehicle(self):
		"""Verify a Desk User without System Manager role cannot create or update Vehicle."""
		# Arrange
		admin_vehicle = create_test_vehicle()
		restricted_user = create_test_user(roles=["Desk User"])
		prev_user = frappe.session.user
		try:
			frappe.set_user(restricted_user.name)
			# Act & Assert: create denied
			unauthorized_doc = create_test_vehicle(insert=False)
			self.assertRaises(frappe.PermissionError, unauthorized_doc.insert)
			# Act & Assert: whitelisted status update denied
			self.assertRaises(
				frappe.PermissionError, set_vehicle_status, admin_vehicle.name, "Maintenance"
			)
		finally:
			frappe.set_user(prev_user)
git