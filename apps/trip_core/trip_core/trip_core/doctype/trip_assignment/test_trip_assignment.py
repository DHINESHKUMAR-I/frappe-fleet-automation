# Copyright (c) 2026, Dhinesh and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, now_datetime, today

from fleet_core.fleet_core.test_utils import (
	create_test_driver,
	create_test_user,
	create_test_vehicle,
)
from trip_core.trip_core.doctype.trip.trip import (
	cancel_trip,
	complete_trip,
	schedule_trip,
	start_trip,
)
from trip_core.trip_core.test_utils import create_test_assignment, create_test_trip

EXTRA_TEST_RECORD_DEPENDENCIES = ["Vehicle", "Driver", "Trip"]
IGNORE_TEST_RECORD_DEPENDENCIES = []


class IntegrationTestTripAssignment(IntegrationTestCase):
	"""CRUD, validation, overlap, and lifecycle tests for Trip Assignment."""

	def test_create_read_and_delete_eligible_assignment(self):
		"""Verify Trip Assignment creation, rate snapshot, reading, and deletion while Assigned."""
		# Arrange
		vehicle = create_test_vehicle(rate_per_km=22.0)
		driver = create_test_driver()
		trip = create_test_trip(planned_distance=100.0)
		# Act
		assignment = create_test_assignment(trip=trip.name, vehicle=vehicle.name, driver=driver.name)
		fetched = frappe.get_doc("Trip Assignment", assignment.name)
		# Assert
		self.assertTrue(assignment.name.startswith("TA-"))
		self.assertEqual(fetched.assignment_status, "Assigned")
		self.assertEqual(fetched.vehicle_rate, 22.0)
		self.assertIsNotNone(fetched.assigned_date)

		# Update remarks while Assigned
		fetched.remarks = "Updated remark"
		fetched.save()
		fetched.reload()
		self.assertEqual(fetched.remarks, "Updated remark")

		# Eligible deletion while Assigned
		assign_name = fetched.name
		fetched.delete()
		self.assertFalse(frappe.db.exists("Trip Assignment", assign_name))

	def test_missing_and_invalid_links_rejected(self):
		"""Verify missing or nonexistent Trip, Vehicle, and Driver links are rejected."""
		# Arrange
		trip = create_test_trip()
		vehicle = create_test_vehicle()
		driver = create_test_driver()
		# Act & Assert: nonexistent references
		self.assertRaises(
			frappe.LinkValidationError,
			create_test_assignment,
			trip="TRIP-INVALID-999",
			vehicle=vehicle.name,
			driver=driver.name,
		)
		self.assertRaises(
			frappe.LinkValidationError,
			create_test_assignment,
			trip=trip.name,
			vehicle="VEH-INVALID-999",
			driver=driver.name,
		)
		self.assertRaises(
			frappe.LinkValidationError,
			create_test_assignment,
			trip=trip.name,
			vehicle=vehicle.name,
			driver="DRV-INVALID-999",
		)

	def test_reject_multiple_active_assignments_for_same_trip(self):
		"""Verify a second Trip Assignment for the same Trip is rejected."""
		# Arrange
		trip = create_test_trip()
		create_test_assignment(trip=trip.name)
		# Act & Assert
		self.assertRaises(frappe.ValidationError, create_test_assignment, trip=trip.name)

	def test_overlapping_and_non_overlapping_vehicle_driver_assignments(self):
		"""Verify overlapping time windows fail while non-overlapping adjacent windows succeed."""
		# Arrange
		vehicle = create_test_vehicle()
		driver = create_test_driver()
		other_vehicle = create_test_vehicle()
		other_driver = create_test_driver()

		t0 = add_to_date(now_datetime(), hours=10)
		t1 = add_to_date(now_datetime(), hours=14)
		t2 = add_to_date(now_datetime(), hours=16)

		trip1 = create_test_trip(scheduled_start=t0, scheduled_end=t1)
		create_test_assignment(trip=trip1.name, vehicle=vehicle.name, driver=driver.name)

		# Overlapping trip (12h - 15h)
		overlap_trip = create_test_trip(
			scheduled_start=add_to_date(t0, hours=2),
			scheduled_end=add_to_date(t1, hours=1),
		)
		# Act & Assert: overlapping vehicle rejected
		self.assertRaises(
			frappe.ValidationError,
			create_test_assignment,
			trip=overlap_trip.name,
			vehicle=vehicle.name,
			driver=other_driver.name,
		)
		# Overlapping driver rejected
		self.assertRaises(
			frappe.ValidationError,
			create_test_assignment,
			trip=overlap_trip.name,
			vehicle=other_vehicle.name,
			driver=driver.name,
		)

		# Non-overlapping boundary trip (starts exactly at t1) succeeds
		adjacent_trip = create_test_trip(scheduled_start=t1, scheduled_end=t2)
		adj_assignment = create_test_assignment(
			trip=adjacent_trip.name, vehicle=vehicle.name, driver=driver.name
		)
		self.assertEqual(adj_assignment.assignment_status, "Assigned")


class CrossAppTestFleetTripIntegration(IntegrationTestCase):
	"""Cross-application tests verifying Fleet Core <-> Trip Core integration."""

	def test_reject_maintenance_inactive_vehicle_and_inactive_expired_driver(self):
		"""Verify Trip Assignment rejects Maintenance/Inactive vehicles and Inactive/Expired drivers."""
		# Arrange
		trip = create_test_trip()
		maint_vehicle = create_test_vehicle(status="Maintenance")
		inactive_vehicle = create_test_vehicle(status="Inactive")
		inactive_driver = create_test_driver(status="Inactive")
		expired_driver = create_test_driver(licence_expiry_date=add_days(today(), -1))
		valid_vehicle = create_test_vehicle()
		valid_driver = create_test_driver()

		# Act & Assert
		self.assertRaises(
			frappe.ValidationError,
			create_test_assignment,
			trip=trip.name,
			vehicle=maint_vehicle.name,
			driver=valid_driver.name,
		)
		self.assertRaises(
			frappe.ValidationError,
			create_test_assignment,
			trip=trip.name,
			vehicle=inactive_vehicle.name,
			driver=valid_driver.name,
		)
		self.assertRaises(
			frappe.ValidationError,
			create_test_assignment,
			trip=trip.name,
			vehicle=valid_vehicle.name,
			driver=inactive_driver.name,
		)
		self.assertRaises(
			frappe.ValidationError,
			create_test_assignment,
			trip=trip.name,
			vehicle=valid_vehicle.name,
			driver=expired_driver.name,
		)

	def test_historical_vehicle_rate_preserved_when_vehicle_rate_changes(self):
		"""Verify Trip Assignment preserves historical vehicle_rate even if Vehicle rate_per_km changes later."""
		# Arrange
		vehicle = create_test_vehicle(rate_per_km=20.0)
		driver = create_test_driver()
		trip = create_test_trip(planned_distance=300.0)
		assignment = create_test_assignment(trip=trip.name, vehicle=vehicle.name, driver=driver.name)
		# Act: update master vehicle rate after assignment
		vehicle.rate_per_km = 35.0
		vehicle.save()
		assignment.reload()
		# Assert
		self.assertEqual(assignment.vehicle_rate, 20.0)

	def test_trip_execution_updates_and_releases_fleet_resources(self):
		"""Verify start_trip marks Vehicle In Trip & Driver On Trip, and complete_trip releases & updates odometer."""
		# Arrange
		vehicle = create_test_vehicle(rate_per_km=20.0, current_odometer=500.0)
		driver = create_test_driver()
		trip = create_test_trip(planned_distance=300.0)
		assignment = create_test_assignment(trip=trip.name, vehicle=vehicle.name, driver=driver.name)

		# Act: schedule & start
		schedule_trip(trip.name)
		start_trip(trip.name)
		vehicle.reload()
		driver.reload()
		assignment.reload()

		# Assert during In Progress
		self.assertEqual(vehicle.status, "In Trip")
		self.assertEqual(driver.status, "On Trip")
		self.assertEqual(assignment.assignment_status, "Active")
		# Active assignment cannot be deleted or modified
		self.assertRaises(frappe.ValidationError, assignment.delete)
		assignment.remarks = "Tamper"
		self.assertRaises(frappe.ValidationError, assignment.save)

		# Act: complete
		complete_trip(trip.name, actual_distance=330.0)
		vehicle.reload()
		driver.reload()
		assignment.reload()

		# Assert after completion
		self.assertEqual(vehicle.status, "Available")
		self.assertEqual(driver.status, "Available")
		self.assertEqual(vehicle.current_odometer, 830.0)
		self.assertEqual(assignment.assignment_status, "Released")

	def test_linked_vehicle_and_driver_cannot_be_deleted(self):
		"""Verify Fleet Core blocks deleting Vehicle/Driver linked to a Trip Assignment."""
		# Arrange
		vehicle = create_test_vehicle()
		driver = create_test_driver()
		trip = create_test_trip()
		create_test_assignment(trip=trip.name, vehicle=vehicle.name, driver=driver.name)
		# Act & Assert
		self.assertRaises(frappe.ValidationError, vehicle.delete)
		self.assertRaises(frappe.ValidationError, driver.delete)

	def test_rescheduling_trip_revalidates_overlaps(self):
		"""Verify schedule_trip revalidates assignment overlaps after Trip dates are modified."""
		# Arrange
		vehicle = create_test_vehicle()
		driver = create_test_driver()
		t1_start = add_to_date(now_datetime(), hours=20)
		t1_end = add_to_date(now_datetime(), hours=24)
		t2_start = add_to_date(now_datetime(), hours=26)
		t2_end = add_to_date(now_datetime(), hours=30)

		trip1 = create_test_trip(scheduled_start=t1_start, scheduled_end=t1_end)
		create_test_assignment(trip=trip1.name, vehicle=vehicle.name, driver=driver.name)
		schedule_trip(trip1.name)

		trip2 = create_test_trip(scheduled_start=t2_start, scheduled_end=t2_end)
		create_test_assignment(trip=trip2.name, vehicle=vehicle.name, driver=driver.name)

		# Act: move trip2 into trip1's window and attempt schedule_trip
		trip2.scheduled_start = add_to_date(t1_start, hours=1)
		trip2.scheduled_end = add_to_date(t1_end, hours=1)
		trip2.save()
		# Assert
		self.assertRaises(frappe.ValidationError, schedule_trip, trip2.name)


class TestTripAssignmentPermissions(IntegrationTestCase):
	"""Role-based permission tests for Trip Assignment."""

	def test_non_system_manager_cannot_create_assignment(self):
		"""Verify Desk User without System Manager role cannot create Trip Assignment."""
		# Arrange
		trip = create_test_trip()
		vehicle = create_test_vehicle()
		driver = create_test_driver()
		restricted_user = create_test_user(roles=["Desk User"])
		prev_user = frappe.session.user
		try:
			frappe.set_user(restricted_user.name)
			# Act & Assert
			doc = create_test_assignment(
				trip=trip.name, vehicle=vehicle.name, driver=driver.name, insert=False
			)
			self.assertRaises(frappe.PermissionError, doc.insert)
		finally:
			frappe.set_user(prev_user)
