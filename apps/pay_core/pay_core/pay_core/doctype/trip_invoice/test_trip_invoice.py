# Copyright (c) 2026, Dhinesh and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_days, today

from fleet_core.fleet_core.test_utils import (
	create_test_driver,
	create_test_user,
	create_test_vehicle,
)
from pay_core.pay_core.doctype.trip_invoice.trip_invoice import (
	calculate_invoice_amounts,
	cancel_invoice,
	compute_invoice_payment_status,
	get_trip_billing_details,
)
from pay_core.pay_core.test_utils import (
	create_completed_trip_with_assignment,
	create_test_invoice,
	create_test_payment,
)
from trip_core.trip_core.doctype.trip.trip import cancel_trip, schedule_trip, start_trip
from trip_core.trip_core.test_utils import create_test_assignment, create_test_trip

EXTRA_TEST_RECORD_DEPENDENCIES = ["Vehicle", "Driver", "Trip", "Trip Assignment"]
IGNORE_TEST_RECORD_DEPENDENCIES = []


class UnitTestTripInvoice(UnitTestCase):
	"""Pure unit tests for Trip Invoice calculation and status functions."""

	def test_calculate_invoice_amounts_reference_example(self):
		"""Verify calculate_invoice_amounts matches independent reference values (Total = 7140)."""
		# Arrange
		actual_distance = 330.0
		rate_per_km = 20.0
		additional_charge = 400.0
		discount = 200.0
		tax_percentage = 5.0
		# Act
		result = calculate_invoice_amounts(
			actual_distance=actual_distance,
			rate_per_km=rate_per_km,
			additional_charge=additional_charge,
			discount=discount,
			tax_percentage=tax_percentage,
		)
		# Assert: independent expected values
		self.assertEqual(result["base_amount"], 6600.0)
		self.assertEqual(result["taxable_amount"], 6800.0)
		self.assertEqual(result["tax_amount"], 340.0)
		self.assertEqual(result["total_amount"], 7140.0)

	def test_calculate_invoice_amounts_zero_and_100_percent_tax_and_rounding(self):
		"""Verify 0% tax, 100% tax, and 2-decimal currency rounding."""
		# Arrange & Act
		zero_tax = calculate_invoice_amounts(100.0, 15.0, additional_charge=50.0, discount=25.0, tax_percentage=0.0)
		full_tax = calculate_invoice_amounts(100.0, 10.0, additional_charge=0.0, discount=0.0, tax_percentage=100.0)
		rounded = calculate_invoice_amounts(10.333, 12.125, additional_charge=0.0, discount=0.0, tax_percentage=5.55)
		# Assert
		self.assertEqual(zero_tax["tax_amount"], 0.0)
		self.assertEqual(zero_tax["total_amount"], 1525.0)
		self.assertEqual(full_tax["tax_amount"], 1000.0)
		self.assertEqual(full_tax["total_amount"], 2000.0)
		self.assertEqual(rounded["base_amount"], 125.29)
		self.assertEqual(rounded["tax_amount"], 6.95)
		self.assertEqual(rounded["total_amount"], 132.24)

	def test_compute_invoice_payment_status_transitions(self):
		"""Verify compute_invoice_payment_status for Unpaid, Partially Paid, Paid, and Cancelled."""
		# Arrange & Act & Assert
		self.assertEqual(compute_invoice_payment_status(7140.0, 0.0, "Unpaid"), (7140.0, "Unpaid"))
		self.assertEqual(compute_invoice_payment_status(7140.0, 3000.0, "Unpaid"), (4140.0, "Partially Paid"))
		self.assertEqual(compute_invoice_payment_status(7140.0, 7140.0, "Partially Paid"), (0.0, "Paid"))
		self.assertEqual(compute_invoice_payment_status(7140.0, 0.0, "Cancelled"), (0.0, "Cancelled"))


class IntegrationTestTripInvoice(IntegrationTestCase):
	"""CRUD, validation, boundary, and lifecycle tests for Trip Invoice."""

	def test_create_read_update_delete_eligible_invoice(self):
		"""Verify Trip Invoice creation, automatic naming, calculation, update, and deletion."""
		# Arrange
		vehicle, _drv, trip, _assign = create_completed_trip_with_assignment(
			rate_per_km=20.0, planned_distance=300.0, actual_distance=330.0
		)
		# Act
		invoice = create_test_invoice(
			trip=trip.name, additional_charge=400.0, discount=200.0, tax_percentage=5.0
		)
		fetched = frappe.get_doc("Trip Invoice", invoice.name)
		# Assert
		self.assertTrue(invoice.name.startswith("TINV-"))
		self.assertEqual(fetched.customer_name, trip.customer_name)
		self.assertEqual(fetched.vehicle, vehicle.name)
		self.assertEqual(fetched.actual_distance, 330.0)
		self.assertEqual(fetched.rate_per_km, 20.0)
		self.assertEqual(fetched.base_amount, 6600.0)
		self.assertEqual(fetched.tax_amount, 340.0)
		self.assertEqual(fetched.total_amount, 7140.0)
		self.assertEqual(fetched.paid_amount, 0.0)
		self.assertEqual(fetched.outstanding_amount, 7140.0)
		self.assertEqual(fetched.status, "Unpaid")

		# Update while unpaid
		fetched.additional_charge = 500.0
		fetched.save()
		fetched.reload()
		self.assertEqual(fetched.total_amount, 7245.0)

		# Eligible deletion (no linked payments)
		inv_name = fetched.name
		fetched.delete()
		self.assertFalse(frappe.db.exists("Trip Invoice", inv_name))

	def test_reject_invoice_for_draft_scheduled_in_progress_and_cancelled_trips(self):
		"""Verify Trip Invoice rejects any Trip not in Completed status."""
		# Arrange: Draft trip
		draft_trip = create_test_trip()
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=draft_trip.name)

		# Scheduled trip
		sched_trip = create_test_trip()
		create_test_assignment(trip=sched_trip.name)
		schedule_trip(sched_trip.name)
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=sched_trip.name)

		# In Progress trip
		in_prog_trip = create_test_trip()
		create_test_assignment(trip=in_prog_trip.name)
		schedule_trip(in_prog_trip.name)
		start_trip(in_prog_trip.name)
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=in_prog_trip.name)

		# Cancelled trip
		cancelled_trip = create_test_trip()
		cancel_trip(cancelled_trip.name)
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=cancelled_trip.name)

	def test_reject_duplicate_active_invoice_for_same_trip(self):
		"""Verify creating a second active Trip Invoice for the same Trip is rejected."""
		# Arrange
		_veh, _drv, trip, _assign = create_completed_trip_with_assignment()
		first = create_test_invoice(trip=trip.name)
		# Act & Assert
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=trip.name)

		# After cancelling first invoice, a new invoice is allowed
		cancel_invoice(first.name)
		second = create_test_invoice(trip=trip.name)
		self.assertEqual(second.status, "Unpaid")

	def test_missing_mandatory_and_invalid_dates_rejected(self):
		"""Verify missing trip/dates and due_date < invoice_date raise ValidationError."""
		# Arrange
		_veh, _drv, trip, _assign = create_completed_trip_with_assignment()
		missing_trip = frappe.get_doc(
			{"doctype": "Trip Invoice", "invoice_date": today(), "due_date": add_days(today(), 5)}
		)
		bad_dates = create_test_invoice(
			trip=trip.name,
			insert=False,
			invoice_date=today(),
			due_date=add_days(today(), -1),
		)
		# Act & Assert
		self.assertRaises(frappe.ValidationError, missing_trip.insert)
		self.assertRaises(frappe.ValidationError, bad_dates.insert)

	def test_boundary_charges_discounts_and_tax_percentages(self):
		"""Verify negative charges, negative/excessive discounts, and out-of-range tax are rejected."""
		# Arrange
		_veh, _drv, trip, _assign = create_completed_trip_with_assignment(
			rate_per_km=20.0, actual_distance=100.0
		)  # base = 2000
		# Act & Assert
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=trip.name, additional_charge=-1.0)
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=trip.name, discount=-1.0)
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=trip.name, discount=2001.0)
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=trip.name, tax_percentage=-0.1)
		self.assertRaises(frappe.ValidationError, create_test_invoice, trip=trip.name, tax_percentage=100.1)

	def test_prevent_financial_modification_and_cancellation_after_payment(self):
		"""Verify invoice financial edits, cancellation, and deletion are blocked after submitted payment."""
		# Arrange
		invoice = create_test_invoice()
		create_test_payment(invoice=invoice.name, payment_amount=500.0, submit=True)
		invoice.reload()
		# Act & Assert: financial edit blocked
		invoice.discount = 100.0
		self.assertRaises(frappe.ValidationError, invoice.save)
		invoice.reload()
		# Cancellation blocked
		self.assertRaises(frappe.ValidationError, cancel_invoice, invoice.name)
		# Deletion blocked
		self.assertRaises(frappe.ValidationError, invoice.delete)


class CrossAppTestTripInvoiceIntegration(IntegrationTestCase):
	"""Cross-application tests verifying Trip Core -> Pay Core billing integration."""

	def test_invoice_fetches_historical_rate_even_if_vehicle_rate_changed(self):


		"""Verify Trip Invoice uses Trip Assignment historical rate rather than updated Vehicle rate."""
		# Arrange
		vehicle, _drv, trip, _assign = create_completed_trip_with_assignment(
			rate_per_km=20.0, planned_distance=300.0, actual_distance=330.0
		)
		# Change Vehicle master rate after trip completion
		vehicle.rate_per_km = 50.0
		vehicle.save()
		# Act
		details = get_trip_billing_details(trip.name)
		invoice = create_test_invoice(trip=trip.name)
		# Assert
		self.assertEqual(details["rate_per_km"], 20.0)
		self.assertEqual(invoice.rate_per_km, 20.0)
		self.assertEqual(invoice.base_amount, 6600.0)


class TestTripInvoicePermissions(IntegrationTestCase):
	"""Role-based permission tests for Trip Invoice."""
	#changes for testing
	def test_non_system_manager_cannot_create_or_cancel_invoice(self):
		"""verify Desk User without System Manager role cannot create or cancel Trip Invoice."""


		# Arrange
		_veh, _drv, trip, _assign = create_completed_trip_with_assignment()
		invoice = create_test_invoice(trip=trip.name)
		restricted_user = create_test_user(roles=["Desk User"])
		prev_user = frappe.session.user
		try:
			frappe.set_user(restricted_user.name)
			# Act & Assert
			self.assertRaises(frappe.PermissionError, get_trip_billing_details, trip.name)
			self.assertRaises(frappe.PermissionError, cancel_invoice, invoice.name)
		finally:
			frappe.set_user(prev_user)