// Copyright (c) 2026, Dhinesh and contributors
// For license information, please see license.txt

const DRIVER_STATUS_COLORS = {
	Available: "green",
	"On Trip": "blue",
	Inactive: "red",
};

frappe.ui.form.on("Driver", {
	refresh(frm) {
		frm.page.clear_indicator();
		if (frm.doc.status && DRIVER_STATUS_COLORS[frm.doc.status]) {
			frm.page.set_indicator(__(frm.doc.status), DRIVER_STATUS_COLORS[frm.doc.status]);
		}

		show_licence_validity_banner(frm);

		if (frm.is_new()) {
			return;
		}

		if (frm.doc.status === "Available") {
			frm.add_custom_button(__("Deactivate"), () => {
				update_driver_status(frm, "Inactive", __("Deactivate this driver?"));
			}, __("Status"));
		} else if (frm.doc.status === "Inactive") {
			frm.add_custom_button(__("Activate"), () => {
				update_driver_status(frm, "Available", __("Activate this driver?"));
			}, __("Status"));
		}
	},

	driver_id(frm) {
		if (frm.doc.driver_id) {
			const normalized = frm.doc.driver_id.trim().replace(/\s+/g, " ").toUpperCase();
			if (normalized !== frm.doc.driver_id) {
				frm.set_value("driver_id", normalized);
			}
		}
	},

	licence_number(frm) {
		if (frm.doc.licence_number) {
			const normalized = frm.doc.licence_number.trim().replace(/\s+/g, " ").toUpperCase();
			if (normalized !== frm.doc.licence_number) {
				frm.set_value("licence_number", normalized);
			}
		}
	},

	licence_expiry_date(frm) {
		show_licence_validity_banner(frm);
	},
});

function show_licence_validity_banner(frm) {
	frm.set_intro("");
	if (!frm.doc.licence_expiry_date) {
		return;
	}
	const today = frappe.datetime.get_today();
	const diff = frappe.datetime.get_diff(frm.doc.licence_expiry_date, today);
	if (diff < 0) {
		frm.set_intro(__("Driving Licence is EXPIRED (expired on {0}). This driver cannot be assigned to trips.", [frm.doc.licence_expiry_date]), "red");
	} else if (diff <= 30) {
		frm.set_intro(__("Driving Licence expires in {0} day(s) ({1}).", [diff, frm.doc.licence_expiry_date]), "orange");
	} else {
		frm.set_intro(__("Driving Licence is valid until {0}.", [frm.doc.licence_expiry_date]), "green");
	}
}

function update_driver_status(frm, status, confirm_message) {
	frappe.confirm(confirm_message, () => {
		frappe.call({
			method: "fleet_core.fleet_core.doctype.driver.driver.set_driver_status",
			args: {
				driver_name: frm.doc.name,
				status: status,
			},
			freeze: true,
			callback(r) {
				if (!r.exc) {
					frappe.show_alert({ message: __("Driver status updated to {0}", [status]), indicator: "green" });
					frm.reload_doc();
				}
			},
		});
	});
}
