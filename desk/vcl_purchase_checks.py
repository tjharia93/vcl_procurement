# API Server Script "VCL Purchase Checks" (method vcl_purchase_checks), live on the Desk until this app is deployed.
# The same rules as vcl_procurement/api/itax_rules.py, itax.py, qbo_desk_rules.py and qbo_desk.py, written for the
# Desk's sandbox: no imports, no regular expressions. Change both together. The app's patch add_itax_fields turns
# this script off, because the app then does the same work.
PI = "Purchase Invoice"
QUEUE = "QBO Bill Push Queue"
CHARGE = "Charge: "
CHARGE_ACCOUNTS = [["duty", "1150040036"], ["idf", "112"], ["mss", "1150040101"], ["rdl", "113"], ["railway", "113"]]
ROW = ["qbo_memo", "tax_qbo_taxcode", "tax_calculation", "qbo_txn_type", "pay_bank_account", "pay_cheque_no", "pay_amount",
       "pay_date", "vat_line_manual", "vat_line_account", "vat_line_amount"]
SILENT = ["did not answer", "unreachable", "responding slowly", "non-json", "returned http", "timed out", "read timed out"]

flt = frappe.utils.flt
cint = frappe.utils.cint
arg = frappe.form_dict
roles = set([r.role for r in frappe.get_all("Has Role", filters={"parent": frappe.session.user, "parenttype": "User"}, fields=["role"], limit_page_length=0)])
if frappe.session.user == "Administrator":
    roles.add("System Manager")


# ---------- iTax ----------
def looks_like_cuin(v):
    v = (v or "").strip()
    if "/" in v:
        return len(v) >= 8
    return len(v) >= 15 and v.replace("-", "").isalnum()


def our_amounts(doc):
    vat = 0.0
    withheld = 0.0
    for t in doc.taxes or []:
        amount = flt(t.base_tax_amount)
        if cint(t.get("is_tax_withholding_account")):
            withheld = withheld + abs(amount)
        elif "vat" in (t.account_head or "").lower():
            vat = vat + (-amount if t.add_deduct_tax == "Deduct" else amount)
    return round(abs(vat), 2), round(abs(flt(doc.base_grand_total)) + withheld, 2)


def itax_status(doc, vat, total):
    if doc.get("custom_purchase_invoice_type") == "Importation" or cint(doc.get("custom_kra_cuin_exempt")):
        return "Not needed"
    if not looks_like_cuin(doc.bill_no):
        return "No KRA number"
    said = doc.get("custom_itax_result")
    if said == "Not made out to VCL's PIN":
        return said
    kra_vat = abs(flt(doc.get("custom_kra_tax_amount")))
    kra_total = abs(flt(doc.get("custom_kra_total_amount")))
    if kra_total or kra_vat:
        if abs(vat - kra_vat) > 1:
            return "VAT differs from KRA"
        if not vat and abs(total - kra_total) > 1:
            return "Total differs from KRA"
        return "Confirmed"
    if said in ["KRA has no such invoice", "KRA did not answer"]:
        return said
    if doc.get("custom_kra_recheck") == "Pending" or cint(doc.get("custom_kra_pending_verification")):
        return "KRA did not answer"
    return "Not checked yet"


def itax_state(doc):
    ours = our_amounts(doc)      # the sandbox cannot unpack "a, b = ..."
    vat = ours[0]
    total = ours[1]
    return {"status": itax_status(doc, vat, total), "vat": vat, "total": total, "kra_vat": flt(doc.get("custom_kra_tax_amount")),
            "kra_total": flt(doc.get("custom_kra_total_amount")), "kra_supplier": doc.get("custom_kra_supplier_name")}


def shown_itax(doc):
    s = itax_state(doc)
    return None if s["status"] == "Not needed" else s


def is_silent(kra):
    if kra.get("valid"):
        return False
    if kra.get("timed_out"):
        return True
    text = str(kra.get("error") or "").lower()
    for w in SILENT:
        if w in text:
            return True
    return False


def check(name):
    doc = readable(name)
    if doc.docstatus == 2:
        frappe.throw("This invoice is cancelled.")
    before = itax_state(doc)
    if before["status"] in ["Not needed", "No KRA number"]:
        before["asked"] = False
        return before
    try:
        kra = frappe.call("vcl_kra_validation.api.validate_cuin", invoice_no=doc.bill_no.strip(), deadline=25)
    except Exception as e:
        kra = {"valid": False, "error": str(e), "timed_out": True}
    kra = kra or {"valid": False, "timed_out": True}
    silent = is_silent(kra)
    values = {"custom_itax_checked_on": frappe.utils.now_datetime()}
    if kra.get("valid"):
        values["custom_kra_supplier_name"] = kra.get("supplier_name") or ""
        values["custom_kra_invoice_number"] = kra.get("trader_system_inv_no") or ""
        values["custom_kra_tax_amount"] = abs(flt(kra.get("tax_amt")))
        values["custom_kra_total_amount"] = abs(flt(kra.get("total_inv_amt")))
        values["custom_kra_pending_verification"] = 0
        values["custom_itax_result"] = "Confirmed" if kra.get("is_vcl_buyer") else "Not made out to VCL's PIN"
    elif silent:
        if doc.get("custom_itax_result") != "Not made out to VCL's PIN":
            values["custom_itax_result"] = "KRA did not answer"
        # The existing 06:30 check asks KRA again, unless the figures were already confirmed.
        if before["status"] != "Confirmed" and doc.get("custom_kra_recheck") != "Pending":
            values["custom_kra_recheck"] = "Pending"
            values["custom_kra_recheck_tries"] = 0
    else:
        values["custom_itax_result"] = "KRA has no such invoice"
    frappe.db.set_value(PI, name, values, update_modified=False)
    doc = frappe.get_doc(PI, name)
    after = itax_state(doc)
    if after["status"] != before["status"]:
        doc.add_comment("Info", "iTax check: %s. KRA VAT %.2f, total %.2f." % (after["status"], after["kra_vat"], after["kra_total"]))
    after["asked"] = True
    after["answered"] = not silent
    after["error"] = kra.get("error")
    after["buyer"] = kra.get("buyer_name")
    after["buyer_pin"] = kra.get("buyer_pin")
    after["kra_date"] = kra.get("inv_date")
    return after


# ---------- QuickBooks ----------
def is_hold(category, reason):
    # On hold unless it is blocked only for a vendor, item, account or tax that was not mapped: choosing it clears that.
    if (category or "") != "BLOCKED":
        return False
    parts = [p.strip() for p in (reason or "").split("; ") if p.strip()]
    if not parts:
        return True
    for p in parts:
        mapping = ("QBO Vendor Map" in p or "QBO Item Map" in p or "QBO Account Map" in p or "QBO Purchase Tax Map" in p
                   or p.startswith("missing bill_no") or p.startswith("missing KRA customs entry") or p.endswith("no item_code and no expense_account"))
        if not mapping:
            return True
    return False


def queue_rows(name):
    return frappe.get_all(QUEUE, filters={"pi": name, "docstatus": ["<", 2]}, order_by="creation desc", limit_page_length=0,
                          fields=["name", "docstatus", "category", "push_status", "block_reason", "qbo_bill_id", "error_message"])


def where(state, text, queue=None, bill=None):
    return {"state": state, "text": text, "queue": queue, "bill_id": bill}


def summary(doc):
    rows = queue_rows(doc.name)
    bill = doc.get("custom_qbo_bill_id")
    for r in rows:
        if r.qbo_bill_id:
            bill = bill or r.qbo_bill_id
    if bill:
        return where("pushed", "In QuickBooks, bill %s" % bill, rows[0].name if rows else None, bill)
    if doc.docstatus != 1:
        return where("draft", "Submit the invoice first")
    if not rows:
        return where("none", "Not sent to QuickBooks")
    for r in rows:
        if is_hold(r.category, r.block_reason):
            return where("hold", "On hold: %s" % (r.block_reason or "no reason given"), r.name)
    row = rows[0]
    for r in rows:
        if r.docstatus == 1:
            row = r
    if row.docstatus == 1:
        if row.push_status == "Failed":
            return where("failed", "QuickBooks refused it: %s" % (row.error_message or "")[:300], row.name)
        return where("sending", "Sent, waiting for QuickBooks", row.name)
    return where("ready", "Not sent to QuickBooks", row.name)


def readable(name):
    doc = frappe.get_doc(PI, name)
    doc.check_permission("read")
    return doc


def can_push():
    return bool(roles.intersection(set(["Accounts Manager", "System Manager"])))


def sendable(name):
    if not can_push():
        frappe.throw("Only an Accounts Manager can send bills to QuickBooks.", frappe.PermissionError)
    doc = readable(name)
    at = summary(doc)
    if at["state"] in ["pushed", "hold", "draft", "sending"]:
        frappe.throw(at["text"], title="Not sent")
    return doc


def is_import(doc):
    return doc.get("custom_purchase_invoice_type") == "Importation"


def bill_date(doc):
    return doc.get("custom_kra_entry_date") if is_import(doc) else (doc.bill_date or doc.posting_date)


def add_lines(row, doc):
    n = 0
    for item in doc.items:
        n = n + 1
        line = {"line_idx": n, "description": (item.description or item.item_name or item.item_code or "")[:1000], "qty": item.qty, "rate": item.rate,
                "amount": item.amount, "erp_item_code": item.item_code, "erp_expense_account": item.expense_account}
        m = frappe.db.get_value("QBO Item Map", {"erp_item_code": item.item_code}, ["qbo_item", "approved"], as_dict=True) if item.item_code else None
        if m and m.approved and m.qbo_item:
            line["routing_kind"] = "Item-based"
            line["qbo_item_override"] = m.qbo_item
            line["qbo_item_name"] = frappe.db.get_value("QBO Item", m.qbo_item, "item_name")
        else:
            m = frappe.db.get_value("QBO Account Map", {"erp_account": item.expense_account}, ["qbo_account", "approved"], as_dict=True) if item.expense_account else None
            if m and m.approved and m.qbo_account:
                line["routing_kind"] = "Account-based"
                line["qbo_account_override"] = m.qbo_account
                line["qbo_account_name"] = frappe.db.get_value("QBO Account", m.qbo_account, "fully_qualified_name")
        row.append("lines", line)


def open_row(doc):
    rows = queue_rows(doc.name)
    if not rows:
        cut = frappe.db.get_single_value("QBO Sync Settings", "earliest_posting_date")
        if cut and frappe.utils.getdate(doc.posting_date) < frappe.utils.getdate(cut):
            frappe.throw("The posting date is before the QuickBooks start date in QBO Sync Settings.")
        if cint(doc.is_return):
            frappe.throw("A debit note is entered in QuickBooks by hand.")
        row = frappe.get_doc({"doctype": QUEUE, "pi": doc.name, "supplier": doc.supplier, "bill_no": doc.bill_no, "txn_date": bill_date(doc),
                              "currency": doc.currency, "exchange_rate": flt(doc.conversion_rate) or 1, "total_amt": doc.grand_total, "category": "NEW",
                              "tax_calculation": "Exclusive", "qbo_txn_type": "Bill",
                              "qbo_docnumber_override": (doc.get("custom_kra_import_number") or "").strip() if is_import(doc) else ""})
        add_lines(row, doc)
        row.insert()
        return row
    pick = rows[0].name
    for r in rows:
        if r.docstatus == 1:
            pick = r.name
    row = frappe.get_doc(QUEUE, pick)
    if row.docstatus == 0 and not row.lines:
        add_lines(row, doc)
        row.save()
    return row


def is_vat(t):
    return "vat" in (t.description or t.account_head or "").lower()


def signed(t, field):
    return (-1 if t.add_deduct_tax == "Deduct" else 1) * flt(t.get(field))


def missing_charges(doc, row):
    if not is_import(doc):
        return []
    by = {}
    for t in doc.taxes or []:
        if cint(t.get("is_tax_withholding_account")) or is_vat(t):
            continue
        key = t.description or t.account_head
        by[key] = by.get(key, 0) + signed(t, "tax_amount")
    out = []
    for key in by:
        amount = round(by[key], 2)
        if abs(amount) <= 0.005:
            continue
        found = False
        for l in row.lines:
            if (l.description or "").strip() == CHARGE + key and abs(flt(l.amount) - amount) <= 0.01:
                found = True
        if not found:
            out.append({"key": key, "amount": amount})
    return out


def tax_rate(name):
    name = (name or "").strip()
    head = name.split("%")[0].strip() if "%" in name else ""
    if head and head.replace(".", "", 1).isdigit():
        return float(head) / 100
    low = name.lower()
    if "exempt" in low or "no vat" in low or "out of scope" in low or "zero" in low:
        return 0.0
    return None


def buys(raw):
    try:
        return bool(((json.loads(raw or "{}").get("PurchaseTaxRateList") or {}).get("TaxRateDetail")))
    except Exception:
        return False


def note(ok, label, why):
    return {"ok": bool(ok), "label": label, "why": why}


def review(doc, row):
    number = (row.get("qbo_docnumber_override") or "").strip() or ((doc.get("custom_kra_import_number") if is_import(doc) else doc.bill_no) or "").strip()
    date = bill_date(doc)
    if row.get("vendor_override"):
        vendor = {"id": row.vendor_override, "name": row.get("vendor_qbo_name") or row.vendor_override, "approved": 1}
    else:
        m = frappe.db.get_value("QBO Vendor Map", {"supplier": doc.supplier}, ["qbo_vendor", "approved"], as_dict=True)
        vendor = {"id": None, "name": None, "approved": 0}
        if m and m.qbo_vendor:
            vendor = {"id": m.qbo_vendor, "name": frappe.db.get_value("QBO Vendor", m.qbo_vendor, "display_name"), "approved": cint(m.approved)}
    known = frappe.get_all("QBO Tax Code", filters={"active": 1}, fields=["name", "tax_code_name", "description", "raw_json"], limit_page_length=0)
    rates = {}
    for c in known:
        rates[c.name] = tax_rate(c.tax_code_name)
    lines = []
    used = [row.get("tax_qbo_taxcode")]
    net = 0.0
    theirs = 0.0
    no_route = []
    no_code = 0
    loose = []
    goods = 0
    fx = flt(doc.conversion_rate) or 1
    how = row.get("tax_calculation") or "Exclusive"
    for l in row.lines:
        lines.append({"name": l.name, "description": l.description or "", "qty": flt(l.qty), "rate": flt(l.rate), "amount": flt(l.amount), "erp_item": l.erp_item_code,
                      "item": l.qbo_item_override or None, "item_name": l.qbo_item_name, "account": l.qbo_account_override or None,
                      "account_name": l.qbo_account_name, "taxcode": l.qbo_taxcode_override or None})
        used.append(l.qbo_taxcode_override)
        if (l.description or "").startswith(CHARGE):
            if not l.qbo_account_override:
                loose.append(l.description[len(CHARGE):])
            continue
        goods = goods + 1
        net = net + flt(l.amount)
        if not (l.qbo_item_override or l.qbo_account_override):
            no_route.append(str(goods))
        rate = rates.get(l.qbo_taxcode_override or row.get("tax_qbo_taxcode") or "")
        if rate is None:
            no_code = no_code + 1
        elif how == "Inclusive":
            theirs = theirs + flt(l.amount) * fx * (1 - 1 / (1 + rate))
        elif how != "Out of Scope":
            theirs = theirs + flt(l.amount) * fx * rate
    ours = 0.0
    withheld = 0.0
    for t in doc.taxes or []:
        if cint(t.get("is_tax_withholding_account")):
            withheld = withheld + abs(flt(t.tax_amount))
        elif is_vat(t):
            ours = ours + signed(t, "base_tax_amount")
    checks = [
        note(number and len(number) <= 21, "Bill number", "missing" if not number else ("%d characters; QuickBooks allows 21" % len(number) if len(number) > 21 else number)),
        note(date, "Bill date", str(date or "missing")),
        note(vendor["name"] and vendor["approved"], "Vendor in QuickBooks", vendor["name"] if vendor["approved"] else "pick the vendor, it is remembered for next time"),
        note(goods and not no_route, "Every line has an item or account", "line " + ", ".join(no_route) + " has none" if no_route else "%d lines" % goods),
        note(goods and abs(round(net, 2) - flt(doc.net_total)) <= 0.01, "Lines add up to the invoice net", "lines %.2f, invoice %.2f" % (net, flt(doc.net_total))),
    ]
    missing = missing_charges(doc, row)
    if missing:
        checks.append(note(False, "Import charges are on the bill", ", ".join([c["key"] for c in missing]) + " not on the bill: press Add import charges"))
    if loose:
        checks.append(note(False, "Every import charge has an account", ", ".join(loose)))
    total = flt(doc.base_grand_total)
    if row.get("qbo_txn_type") == "Expense":
        if not row.get("pay_bank_account"):
            checks.append(note(False, "Payment", "Choose the paying bank account."))
        cheque = str(row.get("pay_cheque_no") or "").strip()
        if not cheque or len(cheque) > 21:
            checks.append(note(False, "Payment", "Enter a cheque number of up to 21 characters."))
        if not row.get("pay_date"):
            checks.append(note(False, "Payment", "Choose the cheque date."))
        if abs(flt(row.get("pay_amount")) - total) > 0.01:
            checks.append(note(False, "Payment", "The cheque amount must equal the invoice total in KES."))
    if cint(row.get("vat_line_manual")):
        typed = flt(row.get("vat_line_amount"))
        every = 0.0
        for l in row.lines:
            every = every + flt(l.amount)
        if not (row.get("vat_line_account") or row.get("tax_qbo_taxcode")):
            checks.append(note(False, "VAT", "Choose a VAT account or goods tax code."))
        if typed <= 0:
            checks.append(note(False, "VAT", "Enter a positive VAT amount."))
        if abs(round(every * fx, 2) + typed - total) > 0.01:
            checks.append(note(False, "VAT", "Lines plus typed VAT must equal the invoice total in KES."))
    else:
        why = "QuickBooks %.2f, invoice %.2f" % (theirs, ours)
        checks.append(note(goods and not no_code and abs(theirs - ours) <= 1, "VAT", ("choose a tax code (" + why + ")") if no_code else why))
    codes = []
    for c in known:
        rate = rates[c.name]
        if c.name in used or (buys(c.raw_json) and rate != 0.14):
            label = c.description or c.tax_code_name or c.name
            codes.append({"value": c.name, "label": "%s (%g%%)" % (label, rate * 100) if rate else label})
    ready = True
    for c in checks:
        ready = ready and c["ok"]
    fields = {}
    for f in ROW:
        fields[f] = row.get(f)
    return {"invoice": doc.name, "queue": row.name, "retry": row.docstatus == 1, "error": row.error_message if row.docstatus == 1 else None,
            "supplier": doc.supplier_name, "docnumber": number, "txn_date": date, "currency": doc.currency, "net_total": doc.net_total,
            "grand_total": doc.grand_total, "base_grand_total": doc.base_grand_total, "withheld": round(withheld, 2),
            "bill_total": round(flt(doc.grand_total) + withheld, 2), "vendor": vendor, "fields": fields, "lines": lines, "checks": checks,
            "taxcodes": codes, "ready": bool(ready), "missing_charges": [c["key"] for c in missing]}


def save_review(name, changes):
    doc = sendable(name)
    row = open_row(doc)
    if changes.get("vendor") and changes["vendor"] != row.get("vendor_override"):
        frappe.call("vcl_compass.api.qbo_push.set_vendor", name=row.name, qbo_vendor=changes["vendor"])   # also remembers it for the supplier
        row = frappe.get_doc(QUEUE, row.name)
    given = changes.get("fields") or {}
    for f in ROW:
        if f in given:
            row.set(f, given[f])
    if "pay_bank_account" in given:
        row.set("pay_bank_name", frappe.db.get_value("QBO Account", given["pay_bank_account"], "fully_qualified_name") if given["pay_bank_account"] else None)
    if "vat_line_account" in given:
        row.set("vat_line_account_name", frappe.db.get_value("QBO Account", given["vat_line_account"], "fully_qualified_name") if given["vat_line_account"] else None)
    edits = changes.get("lines") or {}
    for l in row.lines:
        e = edits.get(l.name)
        if e is None:
            continue
        item = e.get("item") or None
        account = None if item else (e.get("account") or None)
        l.set("routing_kind", "Item-based" if item else ("Account-based" if account else None))
        l.set("qbo_item_override", item)
        l.set("qbo_item_name", frappe.db.get_value("QBO Item", item, "item_name") if item else None)
        l.set("qbo_account_override", account)
        l.set("qbo_account_name", frappe.db.get_value("QBO Account", account, "fully_qualified_name") if account else None)
        l.set("qbo_taxcode_override", e.get("taxcode") or None)
    if cint(changes.get("add_charges")):
        for c in missing_charges(doc, row):
            acc = None
            for pair in CHARGE_ACCOUNTS:
                if not acc and pair[0] in c["key"].lower() and frappe.db.exists("QBO Account", pair[1]):
                    acc = pair[1]
            row.append("lines", {"line_idx": len(row.lines) + 1, "description": CHARGE + c["key"], "qty": 1, "rate": c["amount"], "amount": c["amount"],
                                 "routing_kind": "Account-based", "qbo_account_override": acc, "qbo_taxcode_override": "10",
                                 "qbo_account_name": frappe.db.get_value("QBO Account", acc, "fully_qualified_name") if acc else None})
    row.save()
    return review(doc, row)


def push(name, date_reviewed):
    doc = sendable(name)
    row = open_row(doc)
    found = review(doc, row)
    if not found["ready"]:
        frappe.throw("<br>".join(["%s: %s" % (c["label"], c["why"]) for c in found["checks"] if not c["ok"]]), title="Not ready for QuickBooks")
    if row.docstatus == 1:
        sent = frappe.call("vcl_compass.api.qbo_push.call", path="/push", payload={"queue_name": row.name, "date_reviewed": date_reviewed}) or {}
        if not (sent.get("ok") or sent.get("started")):
            frappe.throw(sent.get("error") or sent.get("stdout_tail") or "The QuickBooks runner did not answer.")
    else:
        if row.category == "BLOCKED":
            row.set("category", "NEW")
            row.set("block_reason", None)
            row.save()
        frappe.call("vcl_compass.api.qbo_push.submit_row", name=row.name, date_reviewed=date_reviewed)
    return summary(frappe.get_doc(PI, name))


def order_bills(po):
    frappe.get_doc("Purchase Order", po).check_permission("read")
    names = frappe.get_all("Purchase Invoice Item", filters={"purchase_order": po, "docstatus": ["<", 2]}, pluck="parent", limit_page_length=0)
    out = []
    for name in sorted(set(names)):
        doc = frappe.get_doc(PI, name)
        if doc.has_permission("read"):
            out.append({"name": name, "bill_no": doc.bill_no, "docstatus": doc.docstatus, "currency": doc.currency, "grand_total": doc.grand_total,
                        "itax": shown_itax(doc), "qbo": summary(doc)})
    return {"bills": out, "can_push": can_push()}


if not roles.intersection(set(["Purchase User", "Purchase Manager", "Accounts User", "Accounts Manager", "System Manager"])):
    frappe.throw("This is for purchasing and accounts.", frappe.PermissionError)
action = arg.get("action")
# A plain link must never send a bill. The sandbox does not show the request's method, so ask for the session's own token.
if action == "push" and (not arg.get("csrf") or arg.get("csrf") != frappe.session.csrf_token):
    frappe.throw("Use the button on the form.", frappe.PermissionError)
if action == "strip":
    invoice = readable(arg.get("name"))
    frappe.response["message"] = {"itax": shown_itax(invoice), "qbo": summary(invoice), "can_push": can_push()}
elif action == "check":
    frappe.response["message"] = check(arg.get("name"))
elif action == "order_bills":
    frappe.response["message"] = order_bills(arg.get("po"))
elif action == "open_review":
    invoice = sendable(arg.get("name"))
    frappe.response["message"] = review(invoice, open_row(invoice))
elif action == "save_review":
    frappe.response["message"] = save_review(arg.get("name"), json.loads(arg.get("changes") or "{}"))
elif action == "push":
    frappe.response["message"] = push(arg.get("name"), cint(arg.get("date_reviewed")))
else:
    frappe.throw("Unknown action.")
