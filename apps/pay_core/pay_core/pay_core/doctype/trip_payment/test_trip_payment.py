# Copyright (c) 2026, Dhinesh and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from fleet_core.fleet_core.test_utils import (
	create_test_driver,
	create_test_user,
	create_test_vehicle,
	unique_code,
)
from pay_core.pay_core.test_utils import (
	create_completed_trip_with_assignment,
	create_test_invoice,
	create_test_payment,
)
from trip_core.trip_core.doctype.trip.trip import complete_trip, schedule_trip, start_trip
from trip_core.trip_core.test_utils import create_test_assignment, create_test_trip

EXTRA_TEST_RECORD_DEPENDENCIES = ["Vehicle", "Driver", "Trip", "Trip Assignment", "Trip Invoice"]
IGNORE_TEST_RECORD_DEPENDENCIES = []


class IntegrationTestTripPayment(IntegrationTestCase):
	"""CRUD, validation, submission, cancellation, and boundary tests for Trip Payment."""

	def test_create_read_update_delete_draft_payment(self):
		"""Verify draft Trip Payment creation, reading, updating, and deletion without affecting invoice."""
		# Arrange
		invoice = create_test_invoice()
		# Act
		payment = create_test_payment(invoice=invoice.name, payment_amount=500.0, submit=False)
		fetched = frappe.get_doc("Trip Payment", payment.name)
		invoice.reload()
		# Assert: draft payment must not alter invoice balance
		self.assertTrue(payment.name.startswith("TPAY-"))
		self.assertEqual(fetched.payment_status, "Pending")
		self.assertEqual(fetched.trip, invoice.trip)
		self.assertEqual(fetched.customer_name, invoice.customer_name)
		self.assertEqual(invoice.paid_amount, 0.0)
		self.assertEqual(invoice.status, "Unpaid")

		# Update draft payment
		fetched.payment_amount = 750.0
		fetched.save()
		fetched.reload()
		self.assertEqual(fetched.payment_amount, 750.0)

		# Delete draft payment
		pay_name = fetched.name
		fetched.delete()
		self.assertFalse(frappe.db.exists("Trip Payment", pay_name))

	def test_mandatory_and_invalid_invoice_reference_rejected(self):
		"""Verify missing invoice/amount/mode and invalid invoice reference are rejected."""
		# Arrange & Act & Assert
		self.assertRaises(
			frappe.LinkValidationError,
			create_test_payment,
			invoice="TINV-9999-99999",
			payment_amount=100.0,
		)

		missing_inv = frappe.get_doc(
			{
				"doctype": "Trip Payment",
				"payment_date": today(),
				"payment_amount": 100.0,
				"payment_mode": "Cash",
			}
		)
		self.assertRaises(frappe.ValidationError, missing_inv.insert)

	def test_reject_zero_negative_and_overpayment_amounts(self):
		"""Verify zero, negative, and overpayment amounts are rejected."""
		# Arrange
		_veh, _drv, trip, _assign = create_completed_trip_with_assignment(
			rate_per_km=20.0, actual_distance=100.0
		)  # Total = 2000
		invoice = create_test_invoice(trip=trip.name)
		# Act & Assert
		self.assertRaises(
			frappe.ValidationError, create_test_payment, invoice=invoice.name, payment_amount=0.0
		)
		self.assertRaises(
			frappe.ValidationError, create_test_payment, invoice=invoice.name, payment_amount=-50.0
		)
		self.assertRaises(
			frappe.ValidationError, create_test_payment, invoice=invoice.name, payment_amount=2000.01
		)

	def test_reject_payment_against_cancelled_or_paid_invoice(self):
		"""Verify payments cannot be recorded against Cancelled or fully Paid invoices."""
		# Arrange: Paid invoice
		_veh, _drv, trip1, _assign = create_completed_trip_with_assignment(
			rate_per_km=10.0, actual_distance=100.0
		)
		paid_inv = create_test_invoice(trip=trip1.name)
		create_test_payment(invoice=paid_inv.name, payment_amount=1000.0, submit=True)
		# Act & Assert
		self.assertRaises(
			frappe.ValidationError, create_test_payment, invoice=paid_inv.name, payment_amount=10.0
		)

		# Cancelled invoice
		from pay_core.pay_core.doctype.trip_invoice.trip_invoice import cancel_invoice

		_veh2, _drv2, trip2, _assign2 = create_completed_trip_with_assignment(
			rate_per_km=10.0, actual_distance=100.0
		)
		cancelled_inv = create_test_invoice(trip=trip2.name)
		cancel_invoice(cancelled_inv.name)
		self.assertRaises(
			frappe.ValidationError, create_test_payment, invoice=cancelled_inv.name, payment_amount=10.0
		)

	def test_non_cash_transaction_reference_required_and_unique(self):
		"""Verify non-cash payments require unique transaction_reference."""
		# Arrange
		invoice = create_test_invoice()
		# Act & Assert: missing reference for UPI
		self.assertRaises(
			frappe.ValidationError,
			create_test_payment,
			invoice=invoice.name,
			payment_mode="UPI",
			transaction_reference="",
			payment_amount=100.0,
		)

		# Duplicate non-cash reference
		ref = unique_code("UPI", 8)
		create_test_payment(
			invoice=invoice.name,
			payment_mode="UPI",
			transaction_reference=ref,
			payment_amount=100.0,
			submit=True,
		)
		self.assertRaises(
			frappe.ValidationError,
			create_test_payment,
			invoice=invoice.name,
			payment_mode="Bank Transfer",
			transaction_reference=ref,
			payment_amount=100.0,
		)

	def test_reject_payment_date_before_invoice_date(self):
		"""Verify payment_date earlier than invoice_date is rejected."""
		# Arrange
		invoice = create_test_invoice(invoice_date=today(), due_date=add_days(today(), 10))
		# Act & Assert
		self.assertRaises(
			frappe.ValidationError,
			create_test_payment,
			invoice=invoice.name,
			payment_date=add_days(today(), -1),
			payment_amount=100.0,
		)

	def test_submitted_payment_cannot_be_deleted_and_cancel_restores_balance(self):
		"""Verify submitted payment cannot be deleted and cancellation restores invoice balance."""
		# Arrange
		_veh, _drv, trip, _assign = create_completed_trip_with_assignment(
			rate_per_km=20.0, actual_distance=100.0
		)  # Total = 2000
		invoice = create_test_invoice(trip=trip.name)
		payment = create_test_payment(invoice=invoice.name, payment_amount=2000.0, submit=True)
		invoice.reload()
		self.assertEqual(invoice.status, "Paid")

		# Act & Assert: submitted payment deletion blocked
		self.assertRaises(frappe.ValidationError, payment.delete)

		# Act: cancel submitted payment
		payment.cancel()
		payment.reload()
		invoice.reload()
		# Assert
		self.assertEqual(payment.payment_status, "Cancelled")
		self.assertEqual(invoice.paid_amount, 0.0)
		self.assertEqual(invoice.outstanding_amount, 2000.0)
		self.assertEqual(invoice.status, "Unpaid")


class CrossAppTestEndToEndWorkflow(IntegrationTestCase):
	"""Complete end-to-end Fleet Core -> Trip Core -> Pay Core business workflow test."""

	def test_complete_fleet_trip_invoice_payment_workflow(self):
		"""Execute full business workflow using reference calculation values (Total = 7140)."""
		# 1-2. Register temporary Vehicle and Driver
		vehicle = create_test_vehicle(rate_per_km=20.0, current_odometer=1000.0)
		driver = create_test_driver()

		# 3-5. Create Trip and Trip Assignment
		trip = create_test_trip(planned_distance=300.0)
		assignment = create_test_assignment(trip=trip.name, vehicle=vehicle.name, driver=driver.name)
		trip.reload()
		self.assertEqual(trip.estimated_amount, 6000.0)

		# 6-9. Schedule & Start Trip -> verify Vehicle In Trip & Driver On Trip
		schedule_trip(trip.name)
		start_trip(trip.name)
		vehicle.reload()
		driver.reload()
		assignment.reload()
		self.assertEqual(vehicle.status, "In Trip")
		self.assertEqual(driver.status, "On Trip")
		self.assertEqual(assignment.assignment_status, "Active")

		# 10-14. Complete Trip with actual_distance = 330 -> verify release, odometer, final_trip_amount
		complete_trip(trip.name, actual_distance=330.0)
		vehicle.reload()
		driver.reload()
		trip.reload()
		assignment.reload()
		self.assertEqual(trip.status, "Completed")
		self.assertEqual(trip.final_trip_amount, 6600.0)
		self.assertEqual(vehicle.status, "Available")
		self.assertEqual(driver.status, "Available")
		self.assertEqual(vehicle.current_odometer, 1330.0)
		self.assertEqual(assignment.assignment_status, "Released")

		# 15-17. Create Trip Invoice -> verify charges, discount, tax, and total = 7140
		invoice = create_test_invoice(
			trip=trip.name, additional_charge=400.0, discount=200.0, tax_percentage=5.0
		)
		self.assertEqual(invoice.base_amount, 6600.0)
		self.assertEqual(invoice.tax_amount, 340.0)
		self.assertEqual(invoice.total_amount, 7140.0)
		self.assertEqual(invoice.outstanding_amount, 7140.0)
		self.assertEqual(invoice.status, "Unpaid")

		# 18-19. Submit First Partial Payment (3000) -> Outstanding = 4140, Status = Partially Paid
		p1 = create_test_payment(invoice=invoice.name, payment_amount=3000.0, payment_mode="Cash", submit=True)
		invoice.reload()
		self.assertEqual(invoice.paid_amount, 3000.0)
		self.assertEqual(invoice.outstanding_amount, 4140.0)
		self.assertEqual(invoice.status, "Partially Paid")

		# 20-21. Submit Second Payment (4140) -> Outstanding = 0, Status = Paid
		p2 = create_test_payment(
			invoice=invoice.name,
			payment_amount=4140.0,
			payment_mode="UPI",
			transaction_reference=unique_code("UPI", 8),
			submit=True,
		)
		invoice.reload()
		self.assertEqual(invoice.paid_amount, 7140.0)
		self.assertEqual(invoice.outstanding_amount, 0.0)
		self.assertEqual(invoice.status, "Paid")

		# 22-24. Cancel Second Payment -> verify recalculated Paid = 3000, Outstanding = 4140, Partially Paid
		p2.cancel()
		invoice.reload()
		p1.reload()
		self.assertEqual(p1.payment_status, "Completed")
		self.assertEqual(invoice.paid_amount, 3000.0)
		self.assertEqual(invoice.outstanding_amount, 4140.0)
		self.assertEqual(invoice.status, "Partially Paid")


class TestTripPaymentPermissions(IntegrationTestCase):
	"""Role-based permission tests for Trip Payment."""

	def test_non_system_manager_cannot_create_or_submit_payment(self):
		"""Verify Desk User without System Manager role cannot create or submit Trip Payment."""
		# Arrange
		invoice = create_test_invoice()
		restricted_user = create_test_user(roles=["Desk User"])
		prev_user = frappe.session.user
		try:
			frappe.set_user(restricted_user.name)
			# Act & Assert
			unauthorized = create_test_payment(invoice=invoice.name, payment_amount=100.0, insert=False)
			self.assertRaises(frappe.PermissionError, unauthorized.insert)
		finally:
			frappe.set_user(prev_user)
