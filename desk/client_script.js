// iTax and QuickBooks buttons. Made from vcl_procurement/public/js/purchase_checks.js by desk/build.py.
// Server side: Server Script "VCL Purchase Checks". The app's patch turns both off once it is deployed.
(() => {
	if (!["tanuj.haria@vimit.com"].includes(frappe.session.user)) return;
	if (window.vcl_purchase_checks) return;
	window.vcl_purchase_checks = true;

	const ITAX = "vcl_procurement.api.itax.";
	const QBO = "vcl_procurement.api.qbo_desk.";
	const esc = (v) => frappe.utils.escape_html(String(v ?? ""));
	const money = (v, currency = "KES") =>
		`${currency} ${flt(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
	const pill = (text, colour) => `<span class="indicator-pill ${colour}">${esc(text)}</span>`;
	const itax_colour = (s) => (s === "Confirmed" ? "green" : ["Not checked yet", "KRA did not answer"].includes(s) ? "orange" : "red");
	const qbo_colour = (s) => ({ pushed: "green", hold: "red", failed: "red", sending: "blue" }[s] || "gray");
	const qbo_short = (q) => ({ hold: __("On hold"), failed: __("Refused"), none: __("Not sent"), ready: __("Not sent") }[q.state] || q.text);

	// ---------- iTax ----------
	async function check_itax(name) {
		const r = await frappe.xcall("vcl_purchase_checks", { action: "check", name }, "POST", { freeze: true, freeze_message: __("Asking KRA. This can take up to 25 seconds.") });
		const line = (label, ours, kra) => {
			const same = Math.abs(ours - kra) <= 1;
			return `<tr><td>${label}</td><td class="text-right">${money(ours)}</td><td class="text-right">${money(kra)}</td>
				<td class="text-right" style="color:var(--${same ? "green" : "red"}-600)">${same ? __("Same") : money(ours - kra)}</td></tr>`;
		};
		let body = `<p>${pill(r.status, itax_colour(r.status))}</p>`;
		if (r.asked && !r.answered) {
			body += `<p>${__("KRA did not answer this time. That says nothing about the invoice. Try again in a few minutes.")}</p>`;
		} else if (r.status === "No KRA number") {
			body += `<p>${__("The Supplier Invoice No is empty or is not a KRA number, so there is nothing to look up.")}</p>`;
		} else if (r.status === "KRA has no such invoice") {
			body += `<p>${__("KRA says: {0}", [esc(r.error)])}</p><p>${__("A new invoice can take a few days to show. Check the number against the supplier's tax invoice; if it is right and still missing, ask the supplier.")}</p>`;
		} else if (r.status === "Not made out to VCL's PIN") {
			body += `<p>${__("KRA has this invoice under {0}, PIN {1}. Ask the supplier to issue it again to VCL's PIN.", [esc(r.buyer || "-"), esc(r.buyer_pin || "-")])}</p>`;
		}
		if (r.kra_total || r.kra_vat) {
			body += `<table class="table table-bordered"><thead><tr><th></th><th class="text-right">${__("Our invoice")}</th><th class="text-right">KRA</th><th class="text-right">${__("Difference")}</th></tr></thead>
				<tbody>${line(__("VAT"), r.vat, r.kra_vat)}${line(__("Total"), r.total, r.kra_total)}</tbody></table>
				<p class="text-muted">${__("Supplier at KRA: {0}", [esc(r.kra_supplier || "-")])}${r.kra_date ? `<br>${__("Invoice date at KRA: {0}", [esc(r.kra_date)])}` : ""}</p>`;
			if (r.status === "Confirmed" && Math.abs(r.total - r.kra_total) > 1)
				body += `<p class="text-muted">${__("The VAT agrees. The totals differ because of charges KRA does not count, such as levies.")}</p>`;
		}
		frappe.msgprint({ title: __("iTax check: {0}", [name]), message: body, wide: true });
		return r;
	}

	// ---------- QuickBooks ----------
	let lists = null;
	// The QuickBooks lists are a copy in ERPNext, read once per page load.
	function load_lists() {
		const get = (doctype, label, filters) =>
			frappe.xcall("frappe.client.get_list", { doctype, fields: ["name", `${label} as label`], filters: [["active", "=", 1], ...filters], limit_page_length: 0, order_by: `${label} asc` });
		lists = lists || Promise.all([
			get("QBO Vendor", "display_name", []),
			get("QBO Account", "fully_qualified_name", []),
			get("QBO Item", "item_name", [["type", "!=", "Category"]]), // a Category is a folder: QuickBooks refuses it on a bill
		]).then(([vendors, accounts, items]) => ({
			vendors: vendors.map((v) => ({ value: v.name, label: v.label })),
			accounts: accounts.map((v) => ({ value: v.name, label: v.label })),
			targets: [
				...accounts.map((v) => ({ value: "account:" + v.name, label: __("Account: {0}", [v.label]) })),
				...items.map((v) => ({ value: "item:" + v.name, label: __("Item: {0}", [v.label]) })),
			],
		})).catch((e) => { lists = null; throw e; });
		return lists;
	}

	async function send_to_quickbooks(name, done) {
		frappe.dom.freeze(__("Reading what will go to QuickBooks"));
		let review, L, history = {};
		try {
			[review, L] = await Promise.all([frappe.xcall("vcl_purchase_checks", { action: "open_review", name }), load_lists()]);
			if (["Purchase User", "Purchase Manager", "System Manager"].some((r) => frappe.user.has_role(r)))
				history = ((await frappe.xcall("vcl_procurement.api.pi.qbo_history", { name })) || {}).items || {};
		} finally {
			frappe.dom.unfreeze();
		}

		let dirty = false, filling = false, rows = {};
		const touch = () => { if (!filling && !dirty) { dirty = true; paint_checks(); } };
		const field = (fieldname, label, fieldtype, more = {}) => ({ fieldname, label: __(label), fieldtype, onchange: touch, ...more });
		const d = new frappe.ui.Dialog({
			title: __("Send {0} to QuickBooks", [name]),
			size: "extra-large",
			fields: [
				{ fieldtype: "HTML", fieldname: "head" },
				{ fieldtype: "Section Break" },
				field("vendor", "Vendor in QuickBooks", "Autocomplete", { options: L.vendors }),
				{ fieldtype: "Column Break" },
				field("tax_qbo_taxcode", "Tax code for all lines", "Select", {
					onchange() {
						if (filling) return;
						// Changing it sets every goods line, as in Compass. Import charges keep their own code.
						Object.values(rows).forEach((r) => { if (!r.charge) r.tax.val(d.get_value("tax_qbo_taxcode") || ""); });
						touch();
					},
				}),
				{ fieldtype: "Section Break", label: __("Lines") },
				{ fieldtype: "HTML", fieldname: "lines" },
				{ fieldtype: "Section Break", label: __("More: note, cheque payment, fixed VAT"), collapsible: 1 },
				field("qbo_memo", "Note on the bill", "Small Text"),
				field("tax_calculation", "Prices are", "Select", { options: [
					{ value: "Exclusive", label: __("Without VAT") }, { value: "Inclusive", label: __("With VAT") }, { value: "Out of Scope", label: __("No VAT at all") }] }),
				{ fieldtype: "Column Break" },
				field("qbo_txn_type", "Send as", "Select", { options: [
					{ value: "Bill", label: __("Bill, owed to the supplier") }, { value: "Expense", label: __("Expense, already paid by cheque") }] }),
				field("pay_bank_account", "Paid from", "Autocomplete", { options: L.accounts, depends_on: "eval:doc.qbo_txn_type=='Expense'" }),
				field("pay_cheque_no", "Cheque number", "Data", { depends_on: "eval:doc.qbo_txn_type=='Expense'" }),
				field("pay_amount", "Cheque amount (KES)", "Float", { precision: 2, depends_on: "eval:doc.qbo_txn_type=='Expense'" }),
				field("pay_date", "Cheque date", "Date", { depends_on: "eval:doc.qbo_txn_type=='Expense'" }),
				field("vat_line_manual", "Send VAT as a fixed amount", "Check"),
				field("vat_line_amount", "VAT amount (KES)", "Float", { precision: 2, depends_on: "vat_line_manual" }),
				field("vat_line_account", "VAT account", "Autocomplete", { options: L.accounts, depends_on: "vat_line_manual" }),
				{ fieldtype: "Section Break" },
				{ fieldtype: "HTML", fieldname: "checks" },
				field("date_reviewed", "I have reviewed the bill date against KRA's date", "Check", { hidden: 1, onchange: null }),
			],
			primary_action_label: __("Send to QuickBooks"),
			primary_action: () => send(),
			secondary_action_label: __("Save and check again"),
			secondary_action: () => save(),
		});

		const FIELDS = ["tax_qbo_taxcode", "tax_calculation", "qbo_txn_type", "qbo_memo", "pay_bank_account", "pay_cheque_no", "pay_amount", "pay_date", "vat_line_manual", "vat_line_account", "vat_line_amount"];
		const html = (f, content) => d.fields_dict[f].$wrapper.html(content);

		function paint_checks() {
			const bad = review.checks.filter((c) => !c.ok);
			html("checks", dirty
				? `<p class="text-muted">${__("You have changes. They are saved and checked again before anything is sent.")}</p>`
				: bad.length
					? `<p><b>${__("Fix these before it can go:")}</b></p>${bad.map((c) => `<p>${pill(__(c.label), "red")} ${esc(c.why)}</p>`).join("")}`
					: `<p>${pill(__("Ready"), "green")} ${__("All {0} checks pass. Nothing is sent until you press Send.", [review.checks.length])}</p>`);
			if (review.missing_charges.length && !dirty) {
				$(`<button class="btn btn-default btn-sm">${__("Add import charges")}: ${esc(review.missing_charges.join(", "))}</button>`)
					.appendTo(d.fields_dict.checks.$wrapper).on("click", () => save({ add_charges: 1 }));
			}
		}

		async function paint() {
			filling = true;
			const foreign = review.currency !== "KES";
			html("head", `${review.error ? `<div class="alert alert-danger">${__("QuickBooks refused it last time:")} ${esc(review.error)}</div>` : ""}
				<div style="display:flex;flex-wrap:wrap;gap:12px 40px">
				${[[__("Supplier"), esc(review.supplier)], [__("Bill number"), esc(review.docnumber || "-")], [__("Bill date"), review.txn_date ? frappe.datetime.str_to_user(review.txn_date) : "-"],
					[__("Bill total"), money(review.bill_total, review.currency) + (review.withheld ? `<br><span class="text-muted small">${__("before {0} withheld", [money(review.withheld, review.currency)])}</span>` : "") + (foreign ? `<br><span class="text-muted">${money(review.base_grand_total)}</span>` : "")]]
					.map(([l, v]) => `<div><div class="text-muted small">${l}</div><b>${v}</b></div>`).join("")}</div>`);
			d.set_df_property("tax_qbo_taxcode", "options", [{ value: "", label: "" }, ...review.taxcodes]);
			// A vendor from an unapproved map is only a suggestion: it is left for the person to pick.
			await d.set_values({ ...review.fields, vendor: review.vendor.approved ? review.vendor.id : null, tax_qbo_taxcode: review.fields.tax_qbo_taxcode || "",
				tax_calculation: review.fields.tax_calculation || "Exclusive", qbo_txn_type: review.fields.qbo_txn_type || "Bill" });
			// Only a phone needs the sideways scroller, and it cuts off the search list, so it gets room for that.
			html("lines", `<div style="${window.innerWidth < 768 ? "overflow-x:auto;min-height:300px" : ""}"><table class="table table-bordered" style="min-width:640px"><thead><tr><th>${__("Item")}</th><th class="text-right">${__("Amount")}</th>
				<th style="width:42%">${__("QuickBooks account or item")}</th><th style="width:20%">${__("Tax code")}</th></tr></thead><tbody></tbody></table></div>`);
			const $body = d.fields_dict.lines.$wrapper.find("tbody");
			rows = {};
			const last_times = [];
			for (const l of review.lines) {
				const $tr = $(`<tr><td>${esc(l.description.slice(0, 90))}<div class="text-muted small">${flt(l.qty)} x ${flt(l.rate)}</div></td>
					<td class="text-right">${money(l.amount, review.currency)}</td><td class="to"></td><td class="tax"></td></tr>`).appendTo($body);
				const target = frappe.ui.form.make_control({ parent: $tr.find(".to"), render_input: true, only_input: true,
					df: { fieldtype: "Autocomplete", fieldname: "to_" + l.name, options: L.targets, placeholder: __("Search accounts and items"), change: touch } });
				const tax = $(`<select class="form-control input-sm"><option value=""></option>${review.taxcodes.map((t) => `<option value="${esc(t.value)}">${esc(t.label)}</option>`).join("")}</select>`)
					.appendTo($tr.find(".tax")).val(l.taxcode || "").on("change", touch);
				const set = (kind, id) => target.set_value(id ? `${kind}:${id}` : "");
				await set(l.item ? "item" : "account", l.item || l.account);
				rows[l.name] = { target, tax, charge: l.description.startsWith("Charge: ") };
				const last = (history[l.erp_item] || [])[0];
				const use = async () => {
					await set(last.route === "Item" ? "item" : "account", last.dest_id);
					if (last.taxcode) tax.val(last.taxcode);
					touch();
				};
				if (last && last.dest_id !== (last.route === "Item" ? l.item : l.account)) {
					$(`<div class="small text-muted" style="margin-top:4px">${__("Last time: {0}", [esc(last.dest_name)])} <a style="text-decoration:underline;color:var(--blue-600)">${__("Use this")}</a></div>`)
						.appendTo($tr.find(".to")).find("a").on("click", use);
					last_times.push(use);
				}
			}
			if (last_times.length > 1)
				$(`<button class="btn btn-default btn-sm" style="margin-bottom:10px">${__("Use last time for all {0} lines", [last_times.length])}</button>`)
					.prependTo(d.fields_dict.lines.$wrapper).on("click", async () => { for (const use of last_times) await use(); });
			// Controls report their first value late, so wait before treating a change as the person's.
			setTimeout(() => (filling = false), 400);
			dirty = false;
			paint_checks();
		}

		async function save(more = {}) {
			const v = {};
			FIELDS.forEach((f) => (v[f] = d.get_value(f) ?? null));
			const lines = {};
			Object.entries(rows).forEach(([n, r]) => {
				const [kind, ...id] = (r.target.get_value() || "").split(":");
				lines[n] = { [kind || "account"]: id.join(":") || null, taxcode: r.tax.val() || null };
			});
			review = await frappe.xcall("vcl_purchase_checks", { action: "save_review", name, changes: JSON.stringify({ fields: v, lines, vendor: d.get_value("vendor") || null, ...more }) }, "POST", { freeze: true });
			await paint();
		}

		async function send() {
			if (dirty) await save();
			if (!review.ready) return frappe.show_alert({ message: __("Not sent. See what needs fixing."), indicator: "red" });
			frappe.confirm(__("Send bill {0} for {1} to QuickBooks as {2}?", [esc(review.docnumber).bold(), money(review.bill_total, review.currency).bold(), esc(review.vendor.name).bold()]), async () => {
				let at;
				try {
					at = await frappe.xcall("vcl_purchase_checks", { action: "push", csrf: frappe.csrf_token, name, date_reviewed: d.get_value("date_reviewed") ? 1 : 0 }, "POST", { freeze: true, freeze_message: __("Sending to QuickBooks") });
				} catch (e) {
					// The server said why in its own message. A bill date that needs a review can be ticked here.
					d.set_df_property("date_reviewed", "hidden", 0);
					return;
				}
				d.hide();
				follow(name, at, done);
			});
		}

		d.show();
		await paint();
	}

	// The office runner sends the bill a few seconds later. Watch for its answer for a minute, then leave it to the pill.
	async function follow(name, at, done) {
		frappe.show_alert({ message: __("Sent. Waiting for QuickBooks."), indicator: "blue" }, 10);
		for (let i = 0; i < 15 && at.state === "sending"; i++) {
			await new Promise((ok) => setTimeout(ok, 4000));
			at = (await frappe.xcall("vcl_purchase_checks", { action: "strip", name })).qbo;
		}
		frappe.show_alert({ message: at.state === "sending" ? __("QuickBooks has not answered yet. The invoice will show it when it does.") : esc(at.text), indicator: qbo_colour(at.state) }, 15);
		if (done) done();
	}

	const reload = (frm, name) => () => { if (frm.doc.name === name && !frm.is_dirty()) frm.reload_doc(); };

	// ---------- the forms ----------
	frappe.ui.form.on("Purchase Invoice", {
		async refresh(frm) {
			frm.layout.wrapper.find(".vcl-purchase-checks").remove(); // the form is reused for the next invoice
			if (frm.is_new() || frm.doc.docstatus === 2) return;
			const name = frm.doc.name;
			const s = await frappe.xcall("vcl_purchase_checks", { action: "strip", name }).catch(() => null);
			if (!s || frm.doc.name !== name) return;
			const group = __("iTax and QuickBooks");
			frm.remove_custom_button(__("Check on iTax"), group);
			frm.remove_custom_button(__("Send to QuickBooks"), group);
			// Above the tabs: the form's own dashboard pills sit out of sight in the Connections tab.
			frm.layout.wrapper.find(".vcl-purchase-checks").remove();
			const pills = [];
			if (s.itax) pills.push(pill(__("iTax: {0}", [__(s.itax.status)]), itax_colour(s.itax.status)));
			if (frm.doc.docstatus === 1) pills.push(pill(__("QuickBooks: {0}", [qbo_short(s.qbo)]), qbo_colour(s.qbo.state)));
			if (pills.length) $(`<div class="vcl-purchase-checks" style="padding:10px 24px 0;display:flex;flex-wrap:wrap;gap:8px">${pills.join("")}</div>`).prependTo(frm.layout.wrapper);
			if (s.itax) {
				frm.add_custom_button(__("Check on iTax"), async () => {
					if (frm.is_dirty()) return frappe.msgprint(__("Save the invoice first."));
					await check_itax(name);
					reload(frm, name)();
				}, group);
			}
			if (frm.doc.docstatus !== 1) return;
			if (s.can_push && s.qbo.state === "hold") frm.add_custom_button(__("Send to QuickBooks"), () => frappe.msgprint({ title: __("On hold"), message: esc(s.qbo.text), indicator: "red" }), group);
			if (s.can_push && ["none", "ready", "failed"].includes(s.qbo.state)) frm.add_custom_button(__("Send to QuickBooks"), () => send_to_quickbooks(name, reload(frm, name)), group);
		},
		bill_no(frm) {
			// The answer was for the old number.
			if (frm.doc.custom_itax_result) frm.set_value("custom_itax_result", null);
		},
	});

	frappe.ui.form.on("Purchase Order", {
		refresh(frm) {
			if (frm.is_new() || frm.doc.docstatus === 2) return;
			frm.add_custom_button(__("iTax and QuickBooks"), () => order_window(frm.doc.name));
		},
	});

	async function order_window(po) {
		const d = new frappe.ui.Dialog({ title: __("Bills for {0}", [po]), size: "large", fields: [{ fieldtype: "HTML", fieldname: "bills" }] });
		async function paint() {
			const r = await frappe.xcall("vcl_purchase_checks", { action: "order_bills", po });
			const $w = d.fields_dict.bills.$wrapper.empty();
			if (!r.bills.length) {
				$w.html(`<p>${__("This order has no bill yet. QuickBooks and iTax work on the supplier's invoice, so create the Purchase Invoice first (Create, Purchase Invoice).")}</p>`);
				return;
			}
			r.bills.forEach((b) => {
				const $b = $(`<div style="border:1px solid var(--border-color);border-radius:8px;padding:12px;margin-bottom:10px">
					<div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap"><b>${frappe.utils.get_form_link("Purchase Invoice", b.name, true)}</b><b>${money(b.grand_total, b.currency)}</b></div>
					<div class="text-muted small">${esc(b.bill_no || __("No supplier invoice number"))}${b.docstatus ? "" : " · " + __("Draft")}</div>
					<p style="margin:8px 0">${b.itax ? pill("iTax: " + __(b.itax.status), itax_colour(b.itax.status)) : pill(__("iTax: not needed"), "gray")} ${pill("QuickBooks: " + qbo_short(b.qbo), qbo_colour(b.qbo.state))}</p>
					${["hold", "failed"].includes(b.qbo.state) ? `<p class="small">${esc(b.qbo.text)}</p>` : ""}<div class="act"></div></div>`).appendTo($w);
				const button = (label, fn) => $(`<button class="btn btn-default btn-sm" style="margin-right:8px">${label}</button>`).appendTo($b.find(".act")).on("click", fn);
				if (b.itax) button(__("Check on iTax"), async () => { await check_itax(b.name); paint(); });
				if (r.can_push && ["none", "ready", "failed"].includes(b.qbo.state)) button(__("Send to QuickBooks"), () => send_to_quickbooks(b.name, paint));
			});
		}
		d.show();
		await paint();
	}
})();
