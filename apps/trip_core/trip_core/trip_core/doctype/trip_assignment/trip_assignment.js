// Copyright (c) 2026, Dhinesh and contributors
// For license information, please see license.txt

const ASSIGNMENT_STATUS_COLORS = {
	Assigned: "blue",
	Active: "orange",
	Released: "green",
	Cancelled: "red",
};

frappe.ui.form.on("Trip Assignment", {
	setup(frm) {
		frm.set_query("trip", () => ({
			filters: {
				status: ["in", ["Draft", "Scheduled"]],
			},
		}));

		frm.set_query("vehicle", () => ({
			filters: {
				status: "Available",
			},
		}));

		frm.set_query("driver", () => ({
			filters: {
				status: "Available",
				licence_expiry_date: [">=", frappe.datetime.get_today()],
			},
		}));
	},

	refresh(frm) {
		frm.page.clear_indicator();
		if (frm.doc.assignment_status && ASSIGNMENT_STATUS_COLORS[frm.doc.assignment_status]) {
			frm.page.set_indicator(
				__(frm.doc.assignment_status),
				ASSIGNMENT_STATUS_COLORS[frm.doc.assignment_status]
			);
		}
	},

	vehicle(frm) {
		if (!frm.doc.vehicle) {
			frm.set_value("vehicle_rate", 0);
			return;
		}
		frappe.db.get_value("Vehicle", frm.doc.vehicle, "rate_per_km", (r) => {
			if (r && r.rate_per_km !== undefined) {
				frm.set_value("vehicle_rate", r.rate_per_km);
			}
		});
	},
});
