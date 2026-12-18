// Material Request: a button to the Ink scan PO step, which shows each brand's stock, last price and lead time.
frappe.ui.form.on('Material Request', {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || frm.doc.material_request_type !== 'Purchase') return;
		if (!['Purchase User', 'Purchase Manager', 'Stock Manager', 'System Manager'].some((r) => frappe.user.has_role(r))) return;
		if (!frappe.boot.page_info || !frappe.boot.page_info['ink-scan']) return;
		if (!(frm.doc.items || []).some((i) => /ink|chemical/i.test(i.item_group || ''))) return;
		frm.add_custom_button(__('Pick ink supplier'), () => frappe.set_route('ink-scan', 'mr', frm.doc.name), __('Create'));
	},
});
