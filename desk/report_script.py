# Report "Unconfirmed iTax Amounts" on the Desk. The rules match vcl_procurement/api/itax_rules.py.
# The sandbox runs this without shared functions, so it is one flat pass.
if not set([r.role for r in frappe.get_all("Has Role", filters={"parent": frappe.session.user, "parenttype": "User"}, fields=["role"], limit_page_length=0)]).intersection(set(["Purchase User", "Purchase Manager", "Accounts User", "Accounts Manager", "System Manager"])):
    frappe.throw("This report is for purchasing and accounts.", frappe.PermissionError)
flt = frappe.utils.flt
cint = frappe.utils.cint
conditions = [["docstatus", "<", 2], ["posting_date", ">=", filters.get("from_date") or "2026-04-01"],
              ["custom_kra_cuin_exempt", "=", 0], ["custom_purchase_invoice_type", "!=", "Importation"]]
if filters.get("drafts") is not None and not cint(filters.get("drafts")):
    conditions.append(["docstatus", "=", 1])
if filters.get("to_date"):
    conditions.append(["posting_date", "<=", filters.get("to_date")])
found = frappe.get_list("Purchase Invoice", filters=conditions, limit_page_length=0,
                        fields=["name", "docstatus", "supplier_name", "bill_no", "bill_date", "base_grand_total", "custom_kra_pending_verification",
                                "custom_kra_recheck", "custom_kra_tax_amount", "custom_kra_total_amount", "custom_itax_result", "custom_itax_checked_on"])
names = []
for i in found:
    names.append(i.name)
vats = {}
held = {}
if names:
    for t in frappe.get_all("Purchase Taxes and Charges", filters={"parenttype": "Purchase Invoice", "parent": ["in", names]}, limit_page_length=0,
                            fields=["parent", "account_head", "add_deduct_tax", "base_tax_amount", "is_tax_withholding_account"]):
        if cint(t.is_tax_withholding_account):
            held[t.parent] = held.get(t.parent, 0) + abs(flt(t.base_tax_amount))
        elif "vat" in (t.account_head or "").lower():
            vats[t.parent] = vats.get(t.parent, 0) + (-flt(t.base_tax_amount) if t.add_deduct_tax == "Deduct" else flt(t.base_tax_amount))
order = ["Not made out to VCL's PIN", "VAT differs from KRA", "Total differs from KRA", "KRA has no such invoice", "No KRA number", "KRA did not answer", "Not checked yet"]
groups = {}
for reason in order:
    groups[reason] = []
for i in found:
    vat = round(abs(vats.get(i.name, 0)), 2)
    total = round(abs(flt(i.base_grand_total)) + held.get(i.name, 0), 2)
    kra_vat = abs(flt(i.custom_kra_tax_amount))
    kra_total = abs(flt(i.custom_kra_total_amount))
    number = (i.bill_no or "").strip()
    is_cuin = len(number) >= 8 if "/" in number else (len(number) >= 15 and number.replace("-", "").isalnum())
    if not is_cuin:
        reason = "No KRA number"
    elif i.custom_itax_result == order[0]:
        reason = order[0]
    elif kra_vat or kra_total:
        if abs(vat - kra_vat) > 1:
            reason = "VAT differs from KRA"
        elif not vat and abs(total - kra_total) > 1:
            reason = "Total differs from KRA"
        else:
            continue
    elif i.custom_itax_result in ["KRA has no such invoice", "KRA did not answer"]:
        reason = i.custom_itax_result
    elif i.custom_kra_recheck == "Pending" or cint(i.custom_kra_pending_verification):
        reason = "KRA did not answer"
    else:
        reason = "Not checked yet"
    if filters.get("reason") and filters.get("reason") != reason:
        continue
    has = bool(kra_vat or kra_total)
    groups[reason].append([-vat, i.name, {"reason": reason, "invoice": i.name, "supplier_name": i.supplier_name, "bill_no": i.bill_no, "bill_date": i.bill_date,
                                          "state": "Submitted" if i.docstatus else "Draft", "vat": vat, "kra_vat": kra_vat if has else None,
                                          "difference": round(vat - kra_vat, 2) if has else None, "total": total, "checked_on": i.custom_itax_checked_on}])
rows = []
for reason in order:
    for entry in sorted(groups[reason]):
        rows.append(entry[2])
columns = [
    {"fieldname": "reason", "label": "Why", "fieldtype": "Data", "width": 190},
    {"fieldname": "invoice", "label": "Invoice", "fieldtype": "Link", "options": "Purchase Invoice", "width": 175},
    {"fieldname": "supplier_name", "label": "Supplier", "fieldtype": "Data", "width": 210},
    {"fieldname": "bill_no", "label": "KRA number", "fieldtype": "Data", "width": 180},
    {"fieldname": "bill_date", "label": "Invoice date", "fieldtype": "Date", "width": 105},
    {"fieldname": "vat", "label": "Our VAT (KES)", "fieldtype": "Float", "precision": 2, "width": 120},
    {"fieldname": "kra_vat", "label": "KRA VAT (KES)", "fieldtype": "Float", "precision": 2, "width": 120},
    {"fieldname": "difference", "label": "Difference", "fieldtype": "Float", "precision": 2, "width": 105},
    {"fieldname": "total", "label": "Our total (KES)", "fieldtype": "Float", "precision": 2, "width": 130},
    {"fieldname": "state", "label": "Status", "fieldtype": "Data", "width": 90},
    {"fieldname": "checked_on", "label": "Last checked", "fieldtype": "Datetime", "width": 150},
]
data = columns, rows
