// Copyright (c) 2026, Dhinesh and contributors
// For license information, please see license.txt

const PAYMENT_STATUS_COLORS = {
	Pending: "orange",
	Completed: "green",
	Cancelled: "red",
};

frappe.ui.form.on("Trip Payment", {
	setup(frm) {
		frm.set_query("invoice", () => ({
			filters: {
				status: ["in", ["Unpaid", "Partially Paid"]],
			},
		}));
	},

	refresh(frm) {
		frm.page.clear_indicator();
		if (frm.doc.payment_status && PAYMENT_STATUS_COLORS[frm.doc.payment_status]) {
			frm.page.set_indicator(
				__(frm.doc.payment_status),
				PAYMENT_STATUS_COLORS[frm.doc.payment_status]
			);
		}
		toggle_transaction_reference(frm);
	},

	payment_mode(frm) {
		toggle_transaction_reference(frm);
	},

	invoice(frm) {
		if (!frm.doc.invoice) {
			frm.set_value("trip", "");
			frm.set_value("customer_name", "");
			return;
		}
		frappe.db.get_value(
			"Trip Invoice",
			frm.doc.invoice,
			["trip", "customer_name", "outstanding_amount"],
			(r) => {
				if (r) {
					frm.set_value("trip", r.trip);
					frm.set_value("customer_name", r.customer_name);
					if (!frm.doc.payment_amount || flt(frm.doc.payment_amount) <= 0) {
						frm.set_value("payment_amount", r.outstanding_amount);
					}
				}
			}
		);
	},
});

function toggle_transaction_reference(frm) {
	const is_non_cash = Boolean(frm.doc.payment_mode && frm.doc.payment_mode !== "Cash");
	frm.set_df_property("transaction_reference", "reqd", is_non_cash ? 1 : 0);
}
