// Copyright (c) 2026, Dhinesh and contributors
// For license information, please see license.txt

const TRIP_STATUS_COLORS = {
	Draft: "grey",
	Scheduled: "blue",
	"In Progress": "orange",
	Completed: "green",
	Cancelled: "red",
};

frappe.ui.form.on("Trip", {
	refresh(frm) {
		frm.page.clear_indicator();
		if (frm.doc.status && TRIP_STATUS_COLORS[frm.doc.status]) {
			frm.page.set_indicator(__(frm.doc.status), TRIP_STATUS_COLORS[frm.doc.status]);
		}

		if (frm.is_new()) {
			return;
		}

		if (frm.doc.status === "Draft") {
			frm.add_custom_button(__("Assign Vehicle & Driver"), () => {
				frappe.new_doc("Trip Assignment", { trip: frm.doc.name });
			}, __("Actions"));

			frm.add_custom_button(__("Schedule Trip"), () => {
				call_trip_action(
					frm,
					"trip_core.trip_core.doctype.trip.trip.schedule_trip",
					{ trip_name: frm.doc.name },
					__("Schedule this trip?")
				);
			}).addClass("btn-primary");

			frm.add_custom_button(__("Cancel Trip"), () => {
				call_trip_action(
					frm,
					"trip_core.trip_core.doctype.trip.trip.cancel_trip",
					{ trip_name: frm.doc.name },
					__("Cancel this trip?")
				);
			}, __("Actions"));
		} else if (frm.doc.status === "Scheduled") {
			frm.add_custom_button(__("Start Trip"), () => {
				call_trip_action(
					frm,
					"trip_core.trip_core.doctype.trip.trip.start_trip",
					{ trip_name: frm.doc.name },
					__("Start this trip? Vehicle and Driver will be marked In Trip / On Trip.")
				);
			}).addClass("btn-primary");

			frm.add_custom_button(__("Cancel Trip"), () => {
				call_trip_action(
					frm,
					"trip_core.trip_core.doctype.trip.trip.cancel_trip",
					{ trip_name: frm.doc.name },
					__("Cancel this scheduled trip and release its assignment?")
				);
			}, __("Actions"));
		} else if (frm.doc.status === "In Progress") {
			frm.add_custom_button(__("Complete Trip"), () => {
				frappe.prompt(
					[
						{
							fieldname: "actual_distance",
							fieldtype: "Float",
							label: __("Actual Distance (KM)"),
							reqd: 1,
							default: frm.doc.actual_distance || frm.doc.planned_distance,
						},
					],
					(values) => {
						if (flt(values.actual_distance) <= 0) {
							frappe.msgprint(__("Actual Distance must be greater than zero."));
							return;
						}
						frappe.call({
							method: "trip_core.trip_core.doctype.trip.trip.complete_trip",
							args: {
								trip_name: frm.doc.name,
								actual_distance: values.actual_distance,
							},
							freeze: true,
							callback(r) {
								if (!r.exc) {
									frappe.show_alert({ message: __("Trip completed successfully."), indicator: "green" });
									frm.reload_doc();
								}
							},
						});
					},
					__("Complete Trip"),
					__("Complete")
				);
			}).addClass("btn-primary");
		}
	},
});

function call_trip_action(frm, method, args, confirm_message) {
	frappe.confirm(confirm_message, () => {
		frappe.call({
			method: method,
			args: args,
			freeze: true,
			callback(r) {
				if (!r.exc) {
					frappe.show_alert({ message: __("Trip updated."), indicator: "green" });
					frm.reload_doc();
				}
			},
		});
	});
}
