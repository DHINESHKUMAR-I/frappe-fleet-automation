# Copyright (c) 2026, Dhinesh and Contributors
# See license.txt for license check




import frappe

from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_to_date, now_datetime

from fleet_core.fleet_core.test_utils import (
	create_test_driver,
	create_test_user,
	create_test_vehicle,
)
from trip_core.trip_core.doctype.trip.trip import (
	calculate_trip_amount,
	cancel_trip,
	complete_trip,
	schedule_trip,
	start_trip,
	validate_trip_status_transition,
)
from trip_core.trip_core.test_utils import create_test_assignment, create_test_trip

EXTRA_TEST_RECORD_DEPENDENCIES = ["Vehicle", "Driver"]
IGNORE_TEST_RECORD_DEPENDENCIES = []


class UnitTestTrip(UnitTestCase):
	"""Pure unit tests for Trip calculation and transition helpers."""

	def test_calculate_trip_amount_reference_values(self):
		"""Verify calculate_trip_amount produces independent expected values (300 * 20 = 6000)."""
		# Arrange
		planned_distance = 300.0
		actual_distance = 330.0
		rate_per_km = 20.0
		# Act & Assert
		self.assertEqual(calculate_trip_amount(planned_distance, rate_per_km), 6000.0)
		self.assertEqual(calculate_trip_amount(actual_distance, rate_per_km), 6600.0)
		self.assertEqual(calculate_trip_amount(10.125, 3.33), 33.72)

	def test_validate_trip_status_transition_rules(self):
		"""Verify valid and invalid Trip status transitions."""
		# Arrange & Act & Assert: valid transitions
		validate_trip_status_transition("Draft", "Scheduled")
		validate_trip_status_transition("Draft", "Cancelled")
		validate_trip_status_transition("Scheduled", "In Progress")
		validate_trip_status_transition("Scheduled", "Cancelled")
		validate_trip_status_transition("In Progress", "Completed")

		# Invalid transitions
		for src, dst in (
			("Draft", "In Progress"),
			("Draft", "Completed"),
			("Scheduled", "Completed"),
			("In Progress", "Cancelled"),
			("Completed", "Cancelled"),
			("Cancelled", "Scheduled"),
		):
			with self.assertRaises(frappe.ValidationError):
				validate_trip_status_transition(src, dst)


class IntegrationTestTrip(IntegrationTestCase):
	"""CRUD, validation, boundary, lifecycle, and cross-app tests for Trip."""

	def test_create_trip_with_automatic_id_and_default_draft_status(self):
		"""Verify Trip creation generates TRIP-.YYYY.-.##### name and defaults to Draft."""
		# Arrange & Act
		trip = create_test_trip(planned_distance=250.0)
		# Assert
		self.assertTrue(trip.name.startswith("TRIP-"))
		self.assertEqual(trip.status, "Draft")
		self.assertEqual(trip.planned_distance, 250.0)
		self.assertEqual(trip.actual_distance, 0.0)

	def test_read_and_update_draft_trip(self):
		"""Verify reading and updating permitted fields on a Draft Trip."""
		# Arrange
		trip = create_test_trip(planned_distance=100.0)
		# Act
		fetched = frappe.get_doc("Trip", trip.name)
		fetched.planned_distance = 150.0
		fetched.destination = "Mysuru"
		fetched.save()
		fetched.reload()
		# Assert
		self.assertEqual(fetched.planned_distance, 150.0)
		self.assertEqual(fetched.destination, "Mysuru")
		self.assertRaises(frappe.DoesNotExistError, frappe.get_doc, "Trip", "TRIP-9999-99999")

	def test_delete_eligible_draft_trip_and_block_active_trip_deletion(self):
		"""Verify Draft unassigned Trip can be deleted, while Scheduled/In Progress cannot."""
		# Arrange
		draft_trip = create_test_trip()
		draft_name = draft_trip.name
		# Act
		draft_trip.delete()
		# Assert
		self.assertFalse(frappe.db.exists("Trip", draft_name))

		# Scheduled trip cannot be deleted
		scheduled_trip = create_test_trip()
		create_test_assignment(trip=scheduled_trip.name)
		schedule_trip(scheduled_trip.name)
		scheduled_trip.reload()
		self.assertRaises(frappe.ValidationError, scheduled_trip.delete)

	def test_missing_mandatory_trip_fields_rejected(self):
		"""Verify missing customer_name, source, destination, or schedule raises ValidationError."""
		# Arrange
		base = {
			"doctype": "Trip",
			"customer_name": "Acme Corp",
			"source": "Chennai",
			"destination": "Madurai",
			"planned_distance": 450.0,
			"scheduled_start": add_to_date(now_datetime(), hours=1),
			"scheduled_end": add_to_date(now_datetime(), hours=8),
		}
		for field in ("customer_name", "source", "destination", "scheduled_start", "scheduled_end"):
			payload = dict(base)
			payload[field] = None if "scheduled" in field else ""
			doc = frappe.get_doc(payload)
			# Act & Assert
			with self.assertRaises(frappe.ValidationError):
				doc.insert()

	def test_reject_identical_source_and_destination(self):
		"""Verify identical source and destination (case-insensitive) are rejected."""
		# Arrange
		doc = create_test_trip(insert=False, source="Chennai", destination="  chennai ")
		# Act & Assert
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_boundary_distances_and_schedule_dates(self):
		"""Verify zero/negative planned_distance, negative actual_distance, and end <= start are rejected."""
		# Arrange
		# changes for testing
		start_dt = add_to_date(now_datetime(), hours=4)
		# Act & Assert
		self.assertRaises(frappe.ValidationError, create_test_trip, planned_distance=0.0)
		self.assertRaises(frappe.ValidationError, create_test_trip, planned_distance=-50.0)
		self.assertRaises(frappe.ValidationError, create_test_trip, actual_distance=-1.0)
		self.assertRaises(
			frappe.ValidationError,
			create_test_trip,
			scheduled_start=start_dt,
			scheduled_end=start_dt,
		)
		self.assertRaises(
			frappe.ValidationError,
			create_test_trip,
			scheduled_start=start_dt,
			scheduled_end=add_to_date(start_dt, hours=-1),
		)

	def test_reject_direct_status_mutation_without_lifecycle_action(self):
		"""Verify bypassing lifecycle actions by directly setting status raises ValidationError."""
		# Arrange
		trip = create_test_trip()
		# Act
		trip.status = "Scheduled"
		# Assert
		self.assertRaises(frappe.ValidationError, trip.save)

	def test_cannot_schedule_or_start_unassigned_trip(self):
		"""Verify schedule_trip fails without a valid Trip Assignment."""
		# Arrange
		trip = create_test_trip()
		# Act & Assert
		self.assertRaises(frappe.ValidationError, schedule_trip, trip.name)

	def test_rescheduling_updates_estimated_amount(self):
		"""Verify updating planned_distance on a Draft trip recalculates estimated_amount."""
		# Arrange
		vehicle = create_test_vehicle(rate_per_km=20.0)
		driver = create_test_driver()
		trip = create_test_trip(planned_distance=100.0)
		create_test_assignment(trip=trip.name, vehicle=vehicle.name, driver=driver.name)
		trip.reload()
		self.assertEqual(trip.estimated_amount, 2000.0)
		# Act
		trip.planned_distance = 300.0
		trip.save()
		trip.reload()
		# Assert
		self.assertEqual(trip.estimated_amount, 6000.0)

	def test_trip_cancellation_releases_assignment_and_blocks_in_progress_cancel(self):
		"""Verify Draft/Scheduled trips can be cancelled (releasing assignment), In Progress cannot."""
		# Arrange: cancel Draft trip with assignment
		trip1 = create_test_trip()
		assign1 = create_test_assignment(trip=trip1.name)
		# Act
		cancel_trip(trip1.name)
		trip1.reload()
		assign1.reload()
		# Assert
		self.assertEqual(trip1.status, "Cancelled")
		self.assertEqual(assign1.assignment_status, "Cancelled")

		# Arrange: start another trip and try to cancel
		trip2 = create_test_trip()
		create_test_assignment(trip=trip2.name)
		schedule_trip(trip2.name)
		start_trip(trip2.name)
		# Act & Assert
		self.assertRaises(frappe.ValidationError, cancel_trip, trip2.name)

	def test_complete_trip_requires_positive_distance_and_prevents_repeat_completion(self):
		"""Verify completion requires actual_distance > 0 and prevents repeated completion / edits."""
		# Arrange
		vehicle = create_test_vehicle(rate_per_km=20.0, current_odometer=1000.0)
		driver = create_test_driver()
		trip = create_test_trip(planned_distance=300.0)
		assignment = create_test_assignment(trip=trip.name, vehicle=vehicle.name, driver=driver.name)
		schedule_trip(trip.name)
		start_trip(trip.name)

		# Act & Assert: zero actual distance rejected
		self.assertRaises(frappe.ValidationError, complete_trip, trip.name, 0.0)

		# Act: valid completion
		complete_trip(trip.name, actual_distance=330.0)
		trip.reload()
		vehicle.reload()
		driver.reload()
		assignment.reload()

		# Assert
		self.assertEqual(trip.status, "Completed")
		self.assertEqual(trip.final_trip_amount, 6600.0)
		self.assertIsNotNone(trip.actual_start)
		self.assertIsNotNone(trip.actual_end)
		self.assertEqual(vehicle.current_odometer, 1330.0)
		self.assertEqual(vehicle.status, "Available")
		self.assertEqual(driver.status, "Available")
		self.assertEqual(assignment.assignment_status, "Released")

		# Repeated completion must fail and not alter odometer
		self.assertRaises(frappe.ValidationError, complete_trip, trip.name, 100.0)
		vehicle.reload()
		self.assertEqual(vehicle.current_odometer, 1330.0)

		# Unauthorized modification of completed trip must fail
		trip.remarks = "Tamper attempt"
		self.assertRaises(frappe.ValidationError, trip.save)


class TestTripPermissions(IntegrationTestCase):
	"""Role-based permission tests for Trip."""

	def test_non_system_manager_cannot_execute_trip_lifecycle_actions(self):
		"""Verify Desk User without System Manager role cannot create or schedule Trips."""
		# Arrange
		trip = create_test_trip()
		create_test_assignment(trip=trip.name)
		restricted_user = create_test_user(roles=["Desk User"])
		prev_user = frappe.session.user
		try:
			frappe.set_user(restricted_user.name)
			# Act & Assert
			self.assertRaises(frappe.PermissionError, create_test_trip)
			self.assertRaises(frappe.PermissionError, schedule_trip, trip.name)
		finally:
			frappe.set_user(prev_user)
