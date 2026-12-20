"""Test-only helper utilities for Pay Core."""

import frappe
from frappe.utils import add_days, today

from fleet_core.fleet_core.test_utils import create_test_driver, create_test_vehicle, unique_code
from trip_core.trip_core.doctype.trip.trip import complete_trip, schedule_trip, start_trip
from trip_core.trip_core.test_utils import create_test_assignment, create_test_trip


def create_completed_trip_with_assignment(
	rate_per_km: float = 20.0,
	planned_distance: float = 300.0,
	actual_distance: float = 330.0,
):
	"""Execute the full Fleet -> Trip lifecycle and return (vehicle, driver, trip, assignment)."""
	vehicle = create_test_vehicle(rate_per_km=rate_per_km)
	driver = create_test_driver()
	trip = create_test_trip(planned_distance=planned_distance)
	assignment = create_test_assignment(trip=trip.name, vehicle=vehicle.name, driver=driver.name)
	schedule_trip(trip.name)
	start_trip(trip.name)
	complete_trip(trip.name, actual_distance=actual_distance)

	vehicle.reload()
	driver.reload()
	trip.reload()
	assignment.reload()
	return vehicle, driver, trip, assignment


def create_test_invoice(trip: str | None = None, insert: bool = True, **overrides):
	"""Create and optionally insert a valid Trip Invoice for a completed Trip."""
	trip_name = trip or create_completed_trip_with_assignment()[2].name
	inv_date = overrides.pop("invoice_date", today())
	due_date = overrides.pop("due_date", add_days(inv_date, 15))

	doc = frappe.get_doc(
		{
			"doctype": "Trip Invoice",
			"trip": trip_name,
			"invoice_date": inv_date,
			"due_date": due_date,
			"additional_charge": overrides.pop("additional_charge", 0.0),
			"discount": overrides.pop("discount", 0.0),
			"tax_percentage": overrides.pop("tax_percentage", 0.0),
			**overrides,
		}
	)
	if insert:
		doc.insert()
	return doc


def create_test_payment(
	invoice: str | None = None,
	insert: bool = True,
	submit: bool = False,
	**overrides,
):
	"""Create and optionally insert/submit a valid Trip Payment."""
	invoice_name = invoice or create_test_invoice().name
	payment_mode = overrides.pop("payment_mode", "Cash")
	tx_ref = overrides.pop(
		"transaction_reference",
		unique_code("TXN", 8) if payment_mode != "Cash" else None,
	)

	doc = frappe.get_doc(
		{
			"doctype": "Trip Payment",
			"invoice": invoice_name,
			"payment_date": overrides.pop("payment_date", today()),
			"payment_amount": overrides.pop("payment_amount", 100.0),
			"payment_mode": payment_mode,
			"transaction_reference": tx_ref,
			"remarks": overrides.pop("remarks", "Automated test payment"),
			**overrides,
		}
	)
	if insert:
		doc.insert()
	if submit:
		doc.submit()
	return doc
