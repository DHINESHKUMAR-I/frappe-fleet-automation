import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate


def calculate_invoice_amounts(
	actual_distance: float,
	rate_per_km: float,
	additional_charge: float = 0.0,
	discount: float = 0.0,
	tax_percentage: float = 0.0,
) -> dict[str, float]:
	"""Pure calculation helper for Trip Invoice amounts."""
	base_amount = flt(flt(actual_distance) * flt(rate_per_km), 2)
	taxable_amount = flt(base_amount + flt(additional_charge) - flt(discount), 2)
	tax_amount = flt(taxable_amount * flt(tax_percentage) / 100.0, 2)
	total_amount = flt(taxable_amount + tax_amount, 2)
	return {
		"base_amount": base_amount,
		"taxable_amount": taxable_amount,
		"tax_amount": tax_amount,
		"total_amount": total_amount,
	}


def compute_invoice_payment_status(
	total_amount: float,
	paid_amount: float,
	current_status: str = "Unpaid",
) -> tuple[float, str]:
	"""Pure helper returning (outstanding_amount, status) for a Trip Invoice."""
	if current_status == "Cancelled":
		return 0.0, "Cancelled"

	total = flt(total_amount, 2)
	paid = flt(paid_amount, 2)
	outstanding = max(0.0, flt(total - paid, 2))

	if paid <= 0:
		status = "Unpaid"
	elif outstanding <= 0:
		status = "Paid"
	else:
		status = "Partially Paid"

	return outstanding, status


class TripInvoice(Document):
	def before_validate(self):
		if not self.status:
			self.status = "Unpaid"
		self.additional_charge = flt(self.additional_charge, 2)
		self.discount = flt(self.discount, 2)
		self.tax_percentage = flt(self.tax_percentage, 2)
		self.paid_amount = flt(self.paid_amount, 2)

	def validate(self):
		self.validate_immutable_after_payment()
		self.validate_trip_and_fetch_details()
		self.validate_duplicate_active_invoice()
		self.validate_dates()
		self.validate_charges_and_tax()
		self.calculate_totals()

	def on_trash(self):
		linked_payment = frappe.db.exists("Trip Payment", {"invoice": self.name})
		if linked_payment:
			frappe.throw(
				_("Cannot delete Trip Invoice {0} because it is linked to Trip Payment {1}.").format(
					self.name, linked_payment
				)
			)

	def validate_immutable_after_payment(self):
		if self.is_new():
			return

		prev = frappe.db.get_value(
			"Trip Invoice",
			self.name,
			["status", "trip", "additional_charge", "discount", "tax_percentage"],
			as_dict=True,
		)
		if not prev:
			return

		if prev.status == "Cancelled" and not self.flags.get("allow_payment_sync"):
			frappe.throw(_("Cannot modify a Cancelled Trip Invoice."))

		if self.flags.get("allow_payment_sync"):
			return

		has_payments = frappe.db.exists("Trip Payment", {"invoice": self.name, "docstatus": 1})
		if has_payments:
			if (
				prev.trip != self.trip
				or flt(prev.additional_charge, 2) != flt(self.additional_charge, 2)
				or flt(prev.discount, 2) != flt(self.discount, 2)
				or flt(prev.tax_percentage, 2) != flt(self.tax_percentage, 2)
			):
				frappe.throw(
					_("Cannot modify financial fields on Trip Invoice {0} after payments have been submitted.").format(
						self.name
					)
				)

	def validate_trip_and_fetch_details(self):
		if not self.trip:
			frappe.throw(_("Trip is required."))

		trip = frappe.db.get_value(
			"Trip",
			self.trip,
			["name", "status", "customer_name", "actual_distance"],
			as_dict=True,
		)
		if not trip:
			frappe.throw(_("Trip {0} does not exist.").format(self.trip))

		if trip.status != "Completed":
			frappe.throw(
				_("Invoices can only be generated for Completed Trips. Trip {0} is currently {1}.").format(
					self.trip, trip.status
				)
			)

		assignment = frappe.db.get_value(
			"Trip Assignment",
			{"trip": self.trip, "assignment_status": ("!=", "Cancelled")},
			["vehicle", "vehicle_rate"],
			as_dict=True,
			order_by="creation desc",
		)
		if not assignment:
			frappe.throw(_("No valid Trip Assignment found for Trip {0}.").format(self.trip))

		self.customer_name = trip.customer_name
		self.vehicle = assignment.vehicle
		self.actual_distance = flt(trip.actual_distance)
		self.rate_per_km = flt(assignment.vehicle_rate, 2)

	def validate_duplicate_active_invoice(self):
		existing = frappe.db.exists(
			"Trip Invoice",
			{
				"trip": self.trip,
				"status": ("!=", "Cancelled"),
				"name": ("!=", self.name or ""),
			},
		)
		if existing:
			frappe.throw(
				_("An active Trip Invoice ({0}) already exists for Trip {1}.").format(existing, self.trip)
			)

	def validate_dates(self):
		if not self.invoice_date or not self.due_date:
			frappe.throw(_("Invoice Date and Due Date are required."))
		if getdate(self.due_date) < getdate(self.invoice_date):
			frappe.throw(_("Due Date cannot be before Invoice Date."))

	def validate_charges_and_tax(self):
		if flt(self.additional_charge) < 0:
			frappe.throw(_("Additional Charge cannot be negative."))
		if flt(self.discount) < 0:
			frappe.throw(_("Discount cannot be negative."))
		if flt(self.tax_percentage) < 0 or flt(self.tax_percentage) > 100:
			frappe.throw(_("Tax Percentage must be between 0 and 100."))

		base = flt(flt(self.actual_distance) * flt(self.rate_per_km), 2)
		if flt(self.discount) > flt(base + flt(self.additional_charge), 2):
			frappe.throw(_("Discount cannot exceed Base Amount plus Additional Charge."))

	def calculate_totals(self):
		amounts = calculate_invoice_amounts(
			actual_distance=self.actual_distance,
			rate_per_km=self.rate_per_km,
			additional_charge=self.additional_charge,
			discount=self.discount,
			tax_percentage=self.tax_percentage,
		)
		self.base_amount = amounts["base_amount"]
		self.tax_amount = amounts["tax_amount"]
		self.total_amount = amounts["total_amount"]

		if not self.is_new():
			paid = frappe.db.sql(
				"""
				SELECT COALESCE(SUM(payment_amount), 0)
				FROM `tabTrip Payment`
				WHERE invoice = %s AND docstatus = 1
				""",
				(self.name,),
			)[0][0]
			self.paid_amount = flt(paid, 2)
		else:
			self.paid_amount = 0.0

		outstanding, status = compute_invoice_payment_status(
			self.total_amount, self.paid_amount, self.status
		)
		self.outstanding_amount = outstanding
		self.status = status


@frappe.whitelist()
def get_trip_billing_details(trip_name: str) -> dict:
	"""Fetch completed trip billing details for Trip Invoice form."""
	if not frappe.has_permission("Trip Invoice", "read"):
		frappe.throw(_("Not permitted."), frappe.PermissionError)

	trip = frappe.db.get_value(
		"Trip",
		trip_name,
		["name", "status", "customer_name", "actual_distance"],
		as_dict=True,
	)
	if not trip:
		frappe.throw(_("Trip {0} does not exist.").format(trip_name))
	if trip.status != "Completed":
		frappe.throw(_("Trip {0} must be Completed before invoicing.").format(trip_name))

	assignment = frappe.db.get_value(
		"Trip Assignment",
		{"trip": trip_name, "assignment_status": ("!=", "Cancelled")},
		["vehicle", "vehicle_rate"],
		as_dict=True,
		order_by="creation desc",
	)
	if not assignment:
		frappe.throw(_("No Trip Assignment found for Trip {0}.").format(trip_name))

	return {
		"customer_name": trip.customer_name,
		"vehicle": assignment.vehicle,
		"actual_distance": flt(trip.actual_distance),
		"rate_per_km": flt(assignment.vehicle_rate, 2),
	}


@frappe.whitelist()
def cancel_invoice(invoice_name: str) -> str:
	"""Cancel an unpaid Trip Invoice if no submitted payments exist."""
	doc = frappe.get_doc("Trip Invoice", invoice_name)
	if not frappe.has_permission("Trip Invoice", "write", doc):
		frappe.throw(_("You do not have permission to cancel this Invoice."), frappe.PermissionError)

	if doc.status == "Cancelled":
		frappe.throw(_("Invoice {0} is already Cancelled.").format(doc.name))

	submitted_payment = frappe.db.exists("Trip Payment", {"invoice": doc.name, "docstatus": 1})
	if submitted_payment:
		frappe.throw(
			_("Cannot cancel Invoice {0} because submitted Trip Payment {1} exists.").format(
				doc.name, submitted_payment
			)
		)

	doc.flags.allow_payment_sync = True
	doc.status = "Cancelled"
	doc.outstanding_amount = 0.0
	doc.save()
	return doc.status
