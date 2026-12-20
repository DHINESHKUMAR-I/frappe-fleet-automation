"""Test-only helper utilities for Trip Core."""

import frappe
from frappe.utils import add_to_date, now_datetime

from fleet_core.fleet_core.test_utils import create_test_driver, create_test_vehicle, unique_code


def create_test_trip(insert: bool = True, **overrides):
	"""Create and optionally insert a valid Trip test record in Draft status."""
	start_dt = overrides.pop("scheduled_start", add_to_date(now_datetime(), hours=2))
	end_dt = overrides.pop("scheduled_end", add_to_date(now_datetime(), hours=6))
	doc = frappe.get_doc(
		{
			"doctype": "Trip",
			"customer_name": overrides.pop("customer_name", f"Customer {unique_code('', 4)}"),
			"source": overrides.pop("source", "Chennai"),
			"destination": overrides.pop("destination", "Bengaluru"),
			"planned_distance": overrides.pop("planned_distance", 300.0),
			"actual_distance": overrides.pop("actual_distance", 0.0),
			"scheduled_start": start_dt,
			"scheduled_end": end_dt,
			"remarks": overrides.pop("remarks", "Automated test trip"),
			**overrides,
		}
	)
	if insert:
		doc.insert()
	return doc


def create_test_assignment(
	trip: str | None = None,
	vehicle: str | None = None,
	driver: str | None = None,
	insert: bool = True,
	**overrides,
):
	"""Create and optionally insert a valid Trip Assignment, auto-creating dependencies if omitted."""
	trip_name = trip or create_test_trip().name
	vehicle_name = vehicle or create_test_vehicle().name
	driver_name = driver or create_test_driver().name

	doc = frappe.get_doc(
		{
			"doctype": "Trip Assignment",
			"trip": trip_name,
			"vehicle": vehicle_name,
			"driver": driver_name,
			"remarks": overrides.pop("remarks", "Automated test assignment"),
			**overrides,
		}
	)
	if insert:
		doc.insert()
	return doc
