// Copyright (c) 2026, Dhinesh and contributors
// For license information, please see license.txt

const VEHICLE_STATUS_COLORS = {
	Available: "green",
	"In Trip": "blue",
	Maintenance: "orange",
	Inactive: "red",
};

frappe.ui.form.on("Vehicle", {
	refresh(frm) {
		frm.page.clear_indicator();
		if (frm.doc.status && VEHICLE_STATUS_COLORS[frm.doc.status]) {
			frm.page.set_indicator(__(frm.doc.status), VEHICLE_STATUS_COLORS[frm.doc.status]);
		}

		if (frm.is_new()) {
			return;
		}

		if (frm.doc.status === "Available") {
			frm.add_custom_button(__("Send to Maintenance"), () => {
				update_vehicle_status(frm, "Maintenance", __("Mark this vehicle as under Maintenance?"));
			}, __("Status"));

			frm.add_custom_button(__("Deactivate"), () => {
				update_vehicle_status(frm, "Inactive", __("Deactivate this vehicle?"));
			}, __("Status"));
		} else if (frm.doc.status === "Maintenance" || frm.doc.status === "Inactive") {
			frm.add_custom_button(__("Mark Available"), () => {
				update_vehicle_status(frm, "Available", __("Mark this vehicle as Available?"));
			}, __("Status"));
		}
	},

	vehicle_number(frm) {
		if (frm.doc.vehicle_number) {
			const normalized = frm.doc.vehicle_number.trim().replace(/\s+/g, " ").toUpperCase();
			if (normalized !== frm.doc.vehicle_number) {
				frm.set_value("vehicle_number", normalized);
			}
		}
	},
});

function update_vehicle_status(frm, status, confirm_message) {
	frappe.confirm(confirm_message, () => {
		frappe.call({
			method: "fleet_core.fleet_core.doctype.vehicle.vehicle.set_vehicle_status",
			args: {
				vehicle_name: frm.doc.name,
				status: status,
			},
			freeze: true,
			callback(r) {
				if (!r.exc) {
					frappe.show_alert({ message: __("Vehicle status updated to {0}", [status]), indicator: "green" });
					frm.reload_doc();
				}
			},
		});
	});
}
