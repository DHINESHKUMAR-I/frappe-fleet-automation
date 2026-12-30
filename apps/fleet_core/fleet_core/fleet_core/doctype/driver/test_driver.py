# Copyright (c) 2026, Dhinesh and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_days, today

from fleet_core.fleet_core.doctype.driver.driver import (
	is_licence_expired,
	normalize_identifier,
	set_driver_status,
)
from fleet_core.fleet_core.test_utils import (
	create_test_driver,
	create_test_user,
	unique_code,
)
from fleet_core.utils import (
	get_driver_details,
	is_driver_available,
	update_driver_status,
)

EXTRA_TEST_RECORD_DEPENDENCIES = []
IGNORE_TEST_RECORD_DEPENDENCIES = []


class UnitTestDriver(UnitTestCase):
	"""Pure unit tests for Driver helper functions."""

	def test_normalize_identifier_trims_and_uppercases(self):
		"""Verify normalize_identifier collapses whitespace and uppercases."""
		# Arrange
		raw = "  drv   001  "
		# Act & Assert
		self.assertEqual(normalize_identifier(raw), "DRV 001")
		self.assertEqual(normalize_identifier(None), "")

	def test_is_licence_expired_boundary_dates(self):
		"""Verify licence expiry checks for past, today, future, and None dates."""
		# Arrange
		ref = "2026-06-15"
		# Act & Assert
		self.assertTrue(is_licence_expired("2026-06-14", reference_date=ref))
		self.assertFalse(is_licence_expired("2026-06-15", reference_date=ref))
		self.assertFalse(is_licence_expired("2026-06-16", reference_date=ref))
		self.assertTrue(is_licence_expired(None, reference_date=ref))


class IntegrationTestDriver(IntegrationTestCase):
	"""CRUD, validation, boundary, default, and lifecycle tests for Driver."""

	def test_create_driver_successfully(self):
		"""Verify valid Driver creation, ID normalization, and initial status."""
		# Arrange
		raw_id = f"  {unique_code('drv', 5).lower()}  "
		raw_lic = f"  {unique_code('lic', 6).lower()}  "
		# Act
		driver = create_test_driver(driver_id=raw_id, licence_number=raw_lic)
		# Assert
		self.assertEqual(driver.name, normalize_identifier(raw_id))
		self.assertEqual(driver.licence_number, normalize_identifier(raw_lic))
		self.assertEqual(driver.status, "Available")

	def test_read_driver_and_missing_driver(self):
		"""Verify reading an existing Driver and DoesNotExistError for nonexistent Driver."""
		# Arrange
		driver = create_test_driver(experience=5.5)
		# Act
		fetched = get_driver_details(driver.name)
		# Assert
		self.assertEqual(fetched.experience, 5.5)
		self.assertRaises(frappe.DoesNotExistError, frappe.get_doc, "Driver", "NONEXISTENT-DRV-999")

	def test_update_driver_details(self):
		"""Verify Driver fields can be updated and persisted."""
		# Arrange
		driver = create_test_driver(experience=2.0)
		# Act
		driver.experience = 4.5
		driver.phone_number = "+919876543210"
		driver.save()
		driver.reload()
		# Assert
		self.assertEqual(driver.experience, 4.5)
		self.assertEqual(driver.phone_number, "+919876543210")

	def test_delete_eligible_driver(self):
		"""Verify an Available Driver without linked trips can be deleted."""
		# Arrange
		driver = create_test_driver()
		name = driver.name
		# Act
		driver.delete()
		# Assert
		self.assertFalse(frappe.db.exists("Driver", name))

	def test_default_status_and_experience_when_omitted(self):
		"""Verify Driver defaults to status='Available' and experience=0 when omitted."""
		# Arrange
		doc = frappe.get_doc(
			{
				"doctype": "Driver",
				"driver_id": unique_code("DEF", 6),
				"driver_name": "Default Driver",
				"phone_number": "9876543210",
				"licence_number": unique_code("DLIC", 6),
				"licence_expiry_date": add_days(today(), 100),
				"joining_date": add_days(today(), -30),
			}
		)
		# Act
		doc.insert()
		# Assert
		self.assertEqual(doc.status, "Available")
		self.assertEqual(doc.experience, 0.0)

	def test_missing_mandatory_driver_fields_rejected(self):
		"""Verify missing mandatory Driver fields raise ValidationError."""
		# Arrange
		base = {
			"doctype": "Driver",
			"driver_id": unique_code("MAND", 5),
			"driver_name": "Mandatory Driver",
			"phone_number": "9876543210",
			"licence_number": unique_code("MLIC", 6),
			"licence_expiry_date": add_days(today(), 100),
			"joining_date": add_days(today(), -30),
		}
		for field in ("driver_id", "driver_name", "phone_number", "licence_number", "licence_expiry_date", "joining_date"):
			payload = dict(base)
			payload[field] = None if "date" in field else ""
			doc = frappe.get_doc(payload)
			# Act & Assert
			with self.assertRaises(frappe.ValidationError):
				doc.insert()

	def test_reject_duplicate_driver_id_and_licence_number(self):
		"""Verify duplicate driver_id and duplicate licence_number (case-insensitive) are rejected."""
		# Arrange
		existing = create_test_driver()
		dup_id = create_test_driver(insert=False, driver_id=existing.driver_id.lower())
		dup_lic = create_test_driver(insert=False, licence_number=existing.licence_number.lower())
		# Act & Assert
		self.assertRaises((frappe.ValidationError, frappe.DuplicateEntryError), dup_id.insert)
		self.assertRaises((frappe.ValidationError, frappe.DuplicateEntryError), dup_lic.insert)

	def test_phone_number_and_email_validation(self):
		"""Verify invalid phone numbers (letters, too short, too long) and invalid email are rejected."""
		# Arrange & Act & Assert
		for bad_phone in ("12345", "abcdefghij", "1234567890123456"):
			doc = create_test_driver(insert=False, phone_number=bad_phone)
			self.assertRaises(frappe.ValidationError, doc.insert)

		bad_email = create_test_driver(insert=False, email="not-an-email")
		self.assertRaises(frappe.ValidationError, bad_email.insert)

		valid_no_email = create_test_driver(email=None, phone_number="98765-43210")
		self.assertEqual(valid_no_email.phone_number, "9876543210")

	def test_reject_negative_experience_and_future_joining_date(self):
		"""Verify negative experience and future joining_date are rejected."""
		# Arrange
		neg_exp = create_test_driver(insert=False, experience=-1.0)
		future_join = create_test_driver(insert=False, joining_date=add_days(today(), 1))
		# Act & Assert
		self.assertRaises(frappe.ValidationError, neg_exp.insert)
		self.assertRaises(frappe.ValidationError, future_join.insert)

	def test_driver_availability_with_expired_licence(self):
		"""Verify is_driver_available returns False when driver licence is expired."""
		# Arrange
		expired_driver = create_test_driver(licence_expiry_date=add_days(today(), -1))
		valid_driver = create_test_driver(licence_expiry_date=today())
		# Act & Assert
		self.assertFalse(is_driver_available(expired_driver.name))
		self.assertTrue(is_driver_available(valid_driver.name))

	def test_invalid_status_and_manual_on_trip_restrictions(self):
		"""Verify invalid status, manual On Trip changes, and On Trip deletion are blocked."""
		# Arrange
		bad_status = create_test_driver(insert=False, status="Suspended")
		new_on_trip = create_test_driver(insert=False, status="On Trip")
		self.assertRaises(frappe.ValidationError, bad_status.insert)
		self.assertRaises(frappe.ValidationError, new_on_trip.insert)

		driver = create_test_driver()
		update_driver_status(driver.name, "On Trip")
		driver.reload()
		# Act & Assert
		driver.status = "Available"
		self.assertRaises(frappe.ValidationError, driver.save)
		driver.reload()
		self.assertRaises(frappe.ValidationError, driver.delete)
		self.assertRaises(frappe.ValidationError, set_driver_status, driver.name, "Inactive")

	def test_driver_activation_and_deactivation(self):
		"""Verify set_driver_status toggles driver between Available and Inactive."""
		# Arrange
		driver = create_test_driver()
		# Act
		set_driver_status(driver.name, "Inactive")
		self.assertFalse(is_driver_available(driver.name))
		set_driver_status(driver.name, "Available")
		# Assert
		self.assertTrue(is_driver_available(driver.name))


class TestDriverPermissions(IntegrationTestCase):
	"""Role-based permission tests for Driver."""

	def test_non_system_manager_cannot_create_or_deactivate_driver(self):
		"""Verify a Desk User without System Manager role cannot create or update Driver."""
		# Arrange
		admin_driver = create_test_driver()
		restricted_user = create_test_user(roles=["Desk User"])
		prev_user = frappe.session.user
		try:
			frappe.set_user(restricted_user.name)
			# Act & Assert
			unauthorized = create_test_driver(insert=False)
			self.assertRaises(frappe.PermissionError, unauthorized.insert)
			self.assertRaises(
				frappe.PermissionError, set_driver_status, admin_driver.name, "Inactive"
			)
		finally:
			frappe.set_user(prev_user)
			
			# testing line