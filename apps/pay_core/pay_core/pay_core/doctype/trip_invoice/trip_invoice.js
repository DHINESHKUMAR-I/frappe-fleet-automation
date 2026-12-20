// Copyright (c) 2026, Dhinesh and contributors
// For license information, please see license.txt

const INVOICE_STATUS_COLORS = {
	Unpaid: "orange",
	"Partially Paid": "blue",
	Paid: "green",
	Cancelled: "red",
};

frappe.ui.form.on("Trip Invoice", {
	setup(frm) {
		frm.set_query("trip", () => ({
			filters: {
				status: "Completed",
			},
		}));
	},

	refresh(frm) {
		frm.page.clear_indicator();
		if (frm.doc.status && INVOICE_STATUS_COLORS[frm.doc.status]) {
			frm.page.set_indicator(__(frm.doc.status), INVOICE_STATUS_COLORS[frm.doc.status]);
		}

		if (frm.is_new()) {
			return;
		}

		if (frm.doc.status === "Unpaid" || frm.doc.status === "Partially Paid") {
			frm.add_custom_button(__("Record Payment"), () => {
				frappe.new_doc("Trip Payment", {
					invoice: frm.doc.name,
				});
			}).addClass("btn-primary");
		}

		if (frm.doc.status === "Unpaid" && flt(frm.doc.paid_amount) === 0) {
			frm.add_custom_button(__("Cancel Invoice"), () => {
				frappe.confirm(__("Cancel this Trip Invoice?"), () => {
					frappe.call({
						method: "pay_core.pay_core.doctype.trip_invoice.trip_invoice.cancel_invoice",
						args: { invoice_name: frm.doc.name },
						freeze: true,
						callback(r) {
							if (!r.exc) {
								frappe.show_alert({ message: __("Invoice cancelled."), indicator: "orange" });
								frm.reload_doc();
							}
						},
					});
				});
			}, __("Actions"));
		}
	},

	trip(frm) {
		if (!frm.doc.trip) {
			frm.set_value("customer_name", "");
			frm.set_value("vehicle", "");
			frm.set_value("actual_distance", 0);
			frm.set_value("rate_per_km", 0);
			recalculate_invoice_preview(frm);
			return;
		}

		frappe.call({
			method: "pay_core.pay_core.doctype.trip_invoice.trip_invoice.get_trip_billing_details",
			args: { trip_name: frm.doc.trip },
			callback(r) {
				if (r.message) {
					frm.set_value("customer_name", r.message.customer_name);
					frm.set_value("vehicle", r.message.vehicle);
					frm.set_value("actual_distance", r.message.actual_distance);
					frm.set_value("rate_per_km", r.message.rate_per_km);
					recalculate_invoice_preview(frm);
				}
			},
		});
	},

	additional_charge(frm) {
		recalculate_invoice_preview(frm);
	},

	discount(frm) {
		recalculate_invoice_preview(frm);
	},

	tax_percentage(frm) {
		recalculate_invoice_preview(frm);
	},
});

function recalculate_invoice_preview(frm) {
	const base = flt(flt(frm.doc.actual_distance) * flt(frm.doc.rate_per_km), 2);
	const taxable = flt(base + flt(frm.doc.additional_charge) - flt(frm.doc.discount), 2);
	const tax = flt((taxable * flt(frm.doc.tax_percentage)) / 100.0, 2);
	const total = flt(taxable + tax, 2);
	const outstanding = Math.max(0, flt(total - flt(frm.doc.paid_amount), 2));

	frm.set_value("base_amount", base);
	frm.set_value("tax_amount", tax);
	frm.set_value("total_amount", total);
	frm.set_value("outstanding_amount", outstanding);
}
