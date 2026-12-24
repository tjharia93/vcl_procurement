frappe.query_reports["Unconfirmed iTax Amounts"] = {
	filters: [
		{ fieldname: "from_date", label: __("From"), fieldtype: "Date", default: "2026-04-01", reqd: 1 },
		{ fieldname: "to_date", label: __("To"), fieldtype: "Date" },
		{
			fieldname: "reason",
			label: __("Why"),
			fieldtype: "Select",
			options: [
				"",
				"Not made out to VCL's PIN",
				"VAT differs from KRA",
				"Total differs from KRA",
				"KRA has no such invoice",
				"No KRA number",
				"KRA did not answer",
				"Not checked yet",
			],
		},
		{ fieldname: "drafts", label: __("Include drafts"), fieldtype: "Check", default: 1 },
	],

	onload(report) {
		// One invoice at a time, from the browser: KRA drops requests when asked too fast, and it can be stopped.
		let stop = false;
		report.page.add_inner_button(__("Check all on iTax"), async () => {
			const names = (frappe.query_report.data || [])
				.filter((r) => r.invoice && r.reason !== "No KRA number")
				.map((r) => r.invoice);
			if (!names.length) return frappe.show_alert(__("Nothing to check."));
			stop = false;
			const count = { confirmed: 0, open: 0, silent: 0, failed: 0 };
			const d = new frappe.ui.Dialog({
				title: __("Checking {0} invoices on iTax", [names.length]),
				fields: [{ fieldtype: "HTML", fieldname: "info" }],
				primary_action_label: __("Stop"),
				primary_action: () => d.hide(),
			});
			d.onhide = () => (stop = true);
			d.show();
			const show = (done) =>
				d.fields_dict.info.$wrapper.html(
					`<p><b>${done} / ${names.length}</b></p><p>${__("Confirmed")}: ${count.confirmed}<br>${__("Still not confirmed")}: ${count.open}<br>${__("KRA did not answer")}: ${count.silent}${count.failed ? `<br>${__("Could not be checked")}: ${count.failed}` : ""}</p>`
				);
			show(0);
			for (let i = 0; i < names.length && !stop; i++) {
				try {
					const r = await frappe.xcall("vcl_purchase_checks", { action: "check", name: names[i] });
					if (r.status === "Confirmed") count.confirmed++;
					else if (r.asked && !r.answered) count.silent++;
					else count.open++;
				} catch (e) {
					count.failed++;
				}
				show(i + 1);
			}
			if (!stop) d.set_title(__("Finished"));
			d.get_primary_btn().text(__("Close"));
			report.refresh();
		});
	},

	formatter(value, row, column, data, default_formatter) {
		const out = default_formatter(value, row, column, data);
		if (!data || !data.reason || column.fieldname !== "reason") return out;
		const waiting = ["Not checked yet", "KRA did not answer"].includes(data.reason);
		return `<span class="indicator-pill ${waiting ? "orange" : "red"}">${out}</span>`;
	},
};
