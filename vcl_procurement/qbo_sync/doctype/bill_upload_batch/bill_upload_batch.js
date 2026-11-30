// Bill Upload Batch: paste rows from Excel, pick names from live ERPNext lists, create the invoices.

frappe.ui.form.on("Bill Upload Batch", {
	setup(frm) {
		const by_company = (extra) => () => ({ filters: { company: frm.doc.company, is_group: 0, disabled: 0, ...extra } });
		frm.set_query("expense_account", "rows", by_company({ root_type: ["in", ["Expense", "Asset", "Liability"]] }));
		frm.set_query("cost_center", "rows", by_company());
		frm.set_query("default_cost_center", by_company());
		frm.set_query("supplier", "rows", () => ({ filters: { disabled: 0 } }));
		frm.set_query("item_code", "rows", () => ({ filters: { disabled: 0 } }));
	},

	refresh(frm) {
		frm.add_custom_button(__("Paste Rows"), () => paste_dialog(frm));
		const waiting = (frm.doc.rows || []).filter((r) => r.post && !r.purchase_invoice).length;
		if (!frm.is_new() && waiting) {
			frm.add_custom_button(__("Create Bills ({0})", [waiting]), () => create_bills(frm)).addClass("btn-primary");
		}
		set_row_colours(frm);
	},
});

frappe.ui.form.on("Bill Upload Row", {
	rows_add(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const prev = (frm.doc.rows || []).filter((r) => r.name !== cdn).slice(-1)[0];
		if (prev) {
			// a new row starts like the one above: same supplier, dates, item and account
			["entry_type", "posting_date", "due_date", "supplier", "item_code", "expense_account", "cost_center", "currency"].forEach(
				(f) => !row[f] && prev[f] && frappe.model.set_value(cdt, cdn, f, prev[f])
			);
		}
	},
	item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.item_code || row.expense_account) return;
		frappe.db
			.get_value("Item Default", { parent: row.item_code, company: frm.doc.company }, "expense_account", null, "Item")
			.then((r) => r.message && r.message.expense_account && frappe.model.set_value(cdt, cdn, "expense_account", r.message.expense_account))
			.catch(() => {});
	},
	qty: (frm, cdt, cdn) => set_amount(cdt, cdn),
	rate: (frm, cdt, cdn) => set_amount(cdt, cdn),
});

function set_amount(cdt, cdn) {
	const r = locals[cdt][cdn];
	frappe.model.set_value(cdt, cdn, "amount", flt(r.qty || 1) * flt(r.rate));
}

function set_row_colours(frm) {
	(frm.fields_dict.rows.grid.grid_rows || []).forEach((gr) => {
		const r = gr.doc;
		const colour = r.purchase_invoice ? "var(--green-highlight-color, #e4f5e9)"
			: (r.result || "").match(/^(Failed|Check)/) ? "var(--red-highlight-color, #fde8e8)" : "";
		$(gr.row).find(".data-row, .grid-static-col").css("background-color", colour);
		if (r.result) $(gr.row).attr("title", r.result);
	});
}

function create_bills(frm) {
	const rows = (frm.doc.rows || []).filter((r) => r.post && !r.purchase_invoice);
	const total = (t) => rows.filter((r) => (r.entry_type === "Credit Note") === t).reduce((s, r) => s + flt(r.amount), 0);
	const msg = __("Create {0} Purchase Invoice(s) as <b>{1}</b>?<br>Bills {2} less credit notes {3} = <b>{4}</b>.<br>Rows that already have an invoice are skipped.", [
		rows.length, frm.doc.post_as, format_currency(total(false)), format_currency(total(true)), format_currency(total(false) - total(true)),
	]);
	frappe.confirm(msg, () => {
		frm.call({ doc: frm.doc, method: "create_bills", freeze: true, freeze_message: __("Creating invoices...") }).then((r) => {
			frm.reload_doc();
			const s = r.message || {};
			frappe.msgprint({
				title: s.failed ? __("Done, with failures") : __("Done"),
				indicator: s.failed ? "orange" : "green",
				message: __("Created {0}. Already in ERPNext (linked, not duplicated): {1}. Failed: {2}. Skipped: {3}.<br>Failed rows show their reason in the Result column (open the row).", [
					s.created, s.linked, s.failed, s.skipped,
				]),
			});
		});
	});
}

function paste_dialog(frm) {
	if (!frm.doc.company) {
		frappe.msgprint(__("Choose the Company first."));
		return;
	}
	const d = new frappe.ui.Dialog({
		title: __("Paste rows from Excel"),
		size: "extra-large",
		fields: [
			{
				fieldtype: "HTML",
				options: `<p class="text-muted">${__("Copy the rows from Excel <b>including the header row</b> and paste below. Columns are matched by their headers (Supplier or Vendor, Bill No, Date, Due Date, Item or Product/Service, Description, Qty, Rate or Amount, Account, Cost Center or Class, Currency, Type, Post?). Credit notes: Type containing 'Credit', or a negative amount. Names are matched to ERPNext; anything not found is left blank for you to pick, and the row is unticked.")}</p>`,
			},
			{ fieldname: "text", fieldtype: "Long Text", label: __("Pasted rows"), reqd: 1 },
			{ fieldname: "replace", fieldtype: "Check", label: __("Replace rows that have no invoice yet") },
		],
		primary_action_label: __("Add Rows"),
		primary_action(values) {
			frappe.call({
				method: "vcl_procurement.qbo_sync.doctype.bill_upload_batch.bill_upload_batch.resolve_rows",
				args: { company: frm.doc.company, text: values.text },
				freeze: true,
			}).then((r) => {
				const out = r.message;
				if (values.replace) {
					frm.doc.rows = (frm.doc.rows || []).filter((x) => x.purchase_invoice);
				}
				out.rows.forEach((row) => {
					const c = frm.add_child("rows", row);
					c.amount = flt(c.qty || 1) * flt(c.rate);
				});
				frm.refresh_field("rows");
				frm.dirty();
				d.hide();
				const used = Object.entries(out.columns).map(([f, h]) => `${h} → ${f}`).join(", ");
				frappe.msgprint({
					title: __("{0} row(s) added", [out.rows.length]),
					indicator: out.problems.length ? "orange" : "green",
					message: `<p class="text-muted">${__("Columns used")}: ${frappe.utils.escape_html(used)}</p>` +
						(out.problems.length
							? `<p>${__("These rows need a look (unticked):")}</p><ul>${out.problems.map((p) => `<li>${frappe.utils.escape_html(p)}</li>`).join("")}</ul>`
							: __("All names found in ERPNext. Save, then Create Bills.")),
				});
			});
		},
	});
	d.show();
}
