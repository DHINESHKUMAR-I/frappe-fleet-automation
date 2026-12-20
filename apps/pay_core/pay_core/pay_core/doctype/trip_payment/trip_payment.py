import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate

from pay_core.pay_core.doctype.trip_invoice.trip_invoice import compute_invoice_payment_status


class TripPayment(Document):
	def before_validate(self):
		if not self.payment_status:
			self.payment_status = "Pending"
		if self.transaction_reference:
			self.transaction_reference = self.transaction_reference.strip()

	def validate(self):
		self.validate_amount()
		self.validate_transaction_reference()
		self.validate_invoice_and_date()

	def before_submit(self):
		# Lock invoice row to prevent concurrent payments from causing overpayment
		invoice_rows = frappe.db.sql(
			"""
			SELECT name, status, total_amount, paid_amount, outstanding_amount
			FROM `tabTrip Invoice`
			WHERE name = %s
			FOR UPDATE
			""",
			(self.invoice,),
			as_dict=True,
		)
		if not invoice_rows:
			frappe.throw(_("Trip Invoice {0} does not exist.").format(self.invoice))

		inv = invoice_rows[0]
		if inv.status == "Cancelled":
			frappe.throw(_("Cannot submit payment against Cancelled Invoice {0}.").format(self.invoice))
		if inv.status == "Paid":
			frappe.throw(_("Invoice {0} is already fully Paid.").format(self.invoice))

		# Recompute authoritative paid sum from submitted payments
		authoritative_paid = flt(
			frappe.db.sql(
				"""
				SELECT COALESCE(SUM(payment_amount), 0)
				FROM `tabTrip Payment`
				WHERE invoice = %s AND docstatus = 1 AND name != %s
				""",
				(self.invoice, self.name),
			)[0][0],
			2,
		)
		remaining = flt(flt(inv.total_amount, 2) - authoritative_paid, 2)
		if flt(self.payment_amount, 2) > remaining:
			frappe.throw(
				_("Payment Amount ({0}) exceeds Invoice Outstanding Amount ({1}).").format(
					flt(self.payment_amount, 2), remaining
				)
			)

		self.payment_status = "Completed"

	def on_submit(self):
		self._sync_invoice_payment_totals()

	def before_cancel(self):
		self.db_set("payment_status", "Cancelled")

	def on_cancel(self):
		self._sync_invoice_payment_totals()

	def validate_amount(self):
		if flt(self.payment_amount) <= 0:
			frappe.throw(_("Payment Amount must be greater than zero."))

	def validate_transaction_reference(self):
		if self.payment_mode != "Cash":
			if not self.transaction_reference:
				frappe.throw(
					_("Transaction Reference is required for {0} payments.").format(self.payment_mode)
				)
			dup = frappe.db.exists(
				"Trip Payment",
				{
					"transaction_reference": self.transaction_reference,
					"payment_mode": ("!=", "Cash"),
					"docstatus": ("!=", 2),
					"name": ("!=", self.name or ""),
				},
			)
			if dup:
				frappe.throw(
					_("Transaction Reference {0} is already used in Trip Payment {1}.").format(
						self.transaction_reference, dup
					)
				)

	def validate_invoice_and_date(self):
		if not self.invoice:
			frappe.throw(_("Invoice is required."))

		inv = frappe.db.get_value(
			"Trip Invoice",
			self.invoice,
			["name", "trip", "customer_name", "invoice_date", "status", "outstanding_amount"],
			as_dict=True,
		)
		if not inv:
			frappe.throw(_("Trip Invoice {0} does not exist.").format(self.invoice))

		self.trip = inv.trip
		self.customer_name = inv.customer_name

		if inv.status == "Cancelled":
			frappe.throw(_("Cannot record payment against Cancelled Invoice {0}.").format(self.invoice))
		if inv.status == "Paid":
			frappe.throw(_("Invoice {0} is already fully Paid.").format(self.invoice))

		if self.payment_date and inv.invoice_date:
			if getdate(self.payment_date) < getdate(inv.invoice_date):
				frappe.throw(
					_("Payment Date ({0}) cannot be before Invoice Date ({1}).").format(
						self.payment_date, inv.invoice_date
					)
				)

		if flt(self.payment_amount, 2) > flt(inv.outstanding_amount, 2):
			frappe.throw(
				_("Payment Amount ({0}) cannot exceed Outstanding Amount ({1}).").format(
					flt(self.payment_amount, 2), flt(inv.outstanding_amount, 2)
				)
			)

	def _sync_invoice_payment_totals(self):
		invoice = frappe.get_doc("Trip Invoice", self.invoice)
		paid_total = flt(
			frappe.db.sql(
				"""
				SELECT COALESCE(SUM(payment_amount), 0)
				FROM `tabTrip Payment`
				WHERE invoice = %s AND docstatus = 1
				""",
				(self.invoice,),
			)[0][0],
			2,
		)
		outstanding, new_status = compute_invoice_payment_status(
			invoice.total_amount, paid_total, invoice.status
		)
		invoice.flags.allow_payment_sync = True
		invoice.paid_amount = paid_total
		invoice.outstanding_amount = outstanding
		invoice.status = new_status
		invoice.save()
