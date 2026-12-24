"""Send a purchase invoice to QuickBooks from the Desk (Tanuj, 24/12/2026).

The Desk window (public/js/purchase_checks.js) reads and edits the invoice's QBO Bill Push Queue row, then pushes it
through vcl_compass.api.qbo_push, the same gate and runner the Compass screen uses. Nothing here talks to QuickBooks.

A row on hold ("QBO Bill 41103 already holds this. Do not push.") is never re-staged, edited or pushed from here:
staging again would wipe the reason, and pushing it would put the bill in QuickBooks twice.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt

from vcl_procurement.api import itax, qbo_desk_rules as desk, resolvers, rules

PI = "Purchase Invoice"
QUEUE = "QBO Bill Push Queue"
PUSH_ROLES = {"Accounts Manager", "System Manager"}      # the same as vcl_compass.api.qbo_push
_ROW = ("qbo_memo", "tax_qbo_taxcode", "tax_calculation", "qbo_txn_type", "pay_bank_account", "pay_cheque_no", "pay_amount",
        "pay_date", "vat_line_manual", "vat_line_account", "vat_line_amount")
_ACCOUNT_NAMES = {"pay_bank_account": "pay_bank_name", "vat_line_account": "vat_line_account_name"}


def _can_push():
    return bool(PUSH_ROLES & set(frappe.get_roles()))


def _gate():
    if not _can_push():
        frappe.throw(_("Only an Accounts Manager can send bills to QuickBooks."), frappe.PermissionError)


def _rows(name):
    return frappe.get_all(QUEUE, filters={"pi": name, "docstatus": ["<", 2]}, order_by="creation desc", limit_page_length=0,
                          fields=["name", "docstatus", "category", "push_status", "block_reason", "qbo_bill_id", "error_message", "modified"])


def _summary(doc, rows=None):
    """Where one invoice stands with QuickBooks: {state, text, bill_id, queue}.

    state: pushed, hold, failed, sending, ready (a draft row), none (no row yet), draft (invoice not submitted).
    """
    rows = _rows(doc.name) if rows is None else rows
    done = next((r for r in rows if r.push_status == "Pushed" and r.qbo_bill_id), None)
    bill = doc.get("custom_qbo_bill_id") or (done.qbo_bill_id if done else None)
    if bill or done:
        return {"state": "pushed", "text": _("In QuickBooks, bill {0}").format(bill), "bill_id": bill, "queue": done.name if done else None}
    if doc.docstatus != 1:
        return {"state": "draft", "text": _("Submit the invoice first"), "bill_id": None, "queue": None}
    if not rows:
        return {"state": "none", "text": _("Not sent to QuickBooks"), "bill_id": None, "queue": None}
    held = next((r for r in rows if desk.is_hold(r.category, r.block_reason)), None)
    if held:
        return {"state": "hold", "text": _("On hold: {0}").format(held.block_reason or _("no reason given")), "bill_id": None, "queue": held.name}
    row = next((r for r in rows if r.docstatus == 1), rows[0])
    if row.docstatus == 1:
        failed = row.push_status == "Failed"
        return {"state": "failed" if failed else "sending", "bill_id": None, "queue": row.name,
                "text": _("QuickBooks refused it: {0}").format((row.error_message or "")[:300]) if failed else _("Sent, waiting for QuickBooks")}
    return {"state": "ready", "text": _("Not sent to QuickBooks"), "bill_id": None, "queue": row.name}


def _needs_itax(status):
    return status != "Not needed"


@frappe.whitelist()
def strip(name):
    """The two status pills on the invoice form, and which buttons this person gets."""
    itax._assert_role()
    doc = frappe.get_doc(PI, name)
    doc.check_permission("read")
    known = itax.state(doc)
    return {"itax": known if _needs_itax(known["status"]) else None, "qbo": _summary(doc), "can_push": _can_push()}


@frappe.whitelist()
def order_bills(po):
    """The invoices raised from a purchase order, each with its iTax and QuickBooks position."""
    itax._assert_role()
    frappe.get_doc("Purchase Order", po).check_permission("read")
    names = frappe.get_all("Purchase Invoice Item", filters={"purchase_order": po, "docstatus": ["<", 2]}, pluck="parent",
                           distinct=True, parent_doctype=PI, limit_page_length=0)
    out = []
    for name in sorted(set(names)):
        doc = frappe.get_doc(PI, name)
        if not doc.has_permission("read"):
            continue
        known = itax.state(doc)
        out.append({"name": name, "bill_no": doc.bill_no, "bill_date": doc.bill_date, "docstatus": doc.docstatus,
                    "currency": doc.currency, "grand_total": doc.grand_total,
                    "itax": known if _needs_itax(known["status"]) else None, "qbo": _summary(doc)})
    return {"bills": out, "can_push": _can_push()}


# --- the review window -----------------------------------------------------------------

def _fill_lines(row, doc):
    """Queue lines from the invoice, each on its approved QuickBooks item or account where one is mapped."""
    for i, item in enumerate(doc.items, start=1):
        line = {"line_idx": i, "description": (item.description or item.item_name or item.item_code or "")[:1000], "qty": item.qty,
                "rate": item.rate, "amount": item.amount, "erp_item_code": item.item_code, "erp_expense_account": item.expense_account}
        mapped = resolvers.resolve_item(item.item_code)
        if mapped and mapped["approved"] and mapped["qbo_id"]:
            line.update(routing_kind="Item-based", qbo_item_override=mapped["qbo_id"], qbo_item_name=mapped["qbo_name"])
        else:
            mapped = resolvers.resolve_account(item.expense_account)
            if mapped and mapped["approved"] and mapped["qbo_id"]:
                line.update(routing_kind="Account-based", qbo_account_override=mapped["qbo_id"], qbo_account_name=mapped["qbo_name"])
        row.append("lines", line)


def _open_row(doc):
    """The queue row to work on, made or completed when needed. Never called for a row on hold."""
    from vcl_procurement.api.staging import stage_pi_to_queue
    rows = _rows(doc.name)
    if not rows:
        made = stage_pi_to_queue(doc)
        if made.get("action") == "skipped":
            why = {"staging_disabled": _("Staging is switched off in QBO Sync Settings."),
                   "before_cutoff": _("The posting date is before the QuickBooks start date in QBO Sync Settings.")}
            frappe.throw(why.get(made.get("reason"), _("This invoice cannot be queued for QuickBooks.")))
        rows = _rows(doc.name)
        if desk.is_hold(rows[0].category, rows[0].block_reason):
            frappe.throw(_("This bill cannot go from here: {0}").format(rows[0].block_reason))
    row = frappe.get_doc(QUEUE, next((r.name for r in rows if r.docstatus == 1), rows[0].name))
    if row.docstatus == 0 and not row.lines:
        _fill_lines(row, doc)
        row.save()
    return row


def _review(doc, row):
    itype = doc.get("custom_purchase_invoice_type")
    docnumber, source = rules.qbo_docnumber(itype, doc.get("custom_kra_import_number"), doc.bill_no, row.get("qbo_docnumber_override"))
    if row.get("vendor_override"):
        vendor = {"id": row.vendor_override, "name": row.get("vendor_qbo_name") or row.vendor_override, "approved": 1}
    else:
        m = resolvers.resolve_supplier(doc.supplier) or {}
        vendor = {"id": m.get("qbo_id"), "name": m.get("qbo_name"), "approved": 1 if m.get("approved") else 0}
    lines = [{"name": l.name, "description": l.description or "", "qty": flt(l.qty), "rate": flt(l.rate), "amount": flt(l.amount),
              "erp_item": l.erp_item_code, "item": l.qbo_item_override or None, "item_name": l.qbo_item_name,
              "account": l.qbo_account_override or None, "account_name": l.qbo_account_name, "taxcode": l.qbo_taxcode_override or None}
             for l in row.lines]
    known = frappe.get_all("QBO Tax Code", filters={"active": 1}, fields=["name", "tax_code_name", "description", "raw_json"], limit_page_length=0)
    codes = {c.name: c.tax_code_name for c in known}
    inv = {"is_import": rules.is_import(itype), "docnumber": docnumber, "net": flt(doc.net_total), "base_grand_total": flt(doc.base_grand_total),
           "txn_date": rules.qbo_txn_date(itype, doc.get("custom_kra_entry_date"), row.get("txn_date") or doc.bill_date, doc.posting_date),
           "fx": flt(doc.conversion_rate) or 1, "taxes": [t.as_dict() for t in doc.taxes]}
    fields = {f: row.get(f) for f in _ROW}
    found = desk.checks(inv, fields, vendor, lines, codes)
    withheld = round(sum(abs(flt(t.tax_amount)) for t in doc.taxes if int(t.get("is_tax_withholding_account") or 0)), 2)
    return {"invoice": doc.name, "queue": row.name, "retry": row.docstatus == 1, "error": row.error_message if row.docstatus == 1 else None,
            "supplier": doc.supplier_name, "docnumber": docnumber, "docnumber_source": source, "txn_date": inv["txn_date"],
            "currency": doc.currency, "net_total": doc.net_total, "grand_total": doc.grand_total, "base_grand_total": doc.base_grand_total,
            # QuickBooks gets the supplier's full bill. Tax we withhold comes off when it is paid, not off the bill.
            "withheld": withheld, "bill_total": round(flt(doc.grand_total) + withheld, 2),
            "invoice_vat": desk.invoice_vat(inv["taxes"]), "vendor": vendor, "fields": fields, "lines": lines, "checks": found,
            "taxcodes": desk.tax_choices(known, {fields["tax_qbo_taxcode"], *(l["taxcode"] for l in lines)}),
            "ready": all(c["ok"] for c in found),
            "missing_charges": [c["key"] for c in desk.missing_charges(desk.expected_charges(inv["taxes"]), lines)] if inv["is_import"] else []}


def _load(name):
    _gate()
    doc = frappe.get_doc(PI, name)
    doc.check_permission("read")
    at = _summary(doc)
    if at["state"] in ("pushed", "hold", "draft", "sending"):
        frappe.throw(at["text"], title=_("Not sent"))
    return doc


@frappe.whitelist(methods=["POST"])
def open_review(name):
    """What would go into QuickBooks for this invoice, with the checks. Makes the queue row when there is none."""
    doc = _load(name)
    return _review(doc, _open_row(doc))


@frappe.whitelist(methods=["POST"])
def save_review(name, changes):
    """Save the window's edits on the queue row and check again. `changes`: {fields, lines: {row name: {item|account, taxcode}}, vendor, add_charges}."""
    doc = _load(name)
    changes = json.loads(changes) if isinstance(changes, str) else changes or {}
    row = _open_row(doc)
    if changes.get("vendor") and changes["vendor"] != row.get("vendor_override"):
        # Also teaches the vendor map, as picking a vendor in Compass does.
        frappe.get_attr("vcl_compass.api.qbo_push.set_vendor")(row.name, changes["vendor"])
        row.reload()
    for f, v in (changes.get("fields") or {}).items():
        if f in _ROW:
            row.set(f, v)
            if f in _ACCOUNT_NAMES:
                row.set(_ACCOUNT_NAMES[f], frappe.db.get_value("QBO Account", v, "fully_qualified_name") if v else None)
    edits = changes.get("lines") or {}
    for l in row.lines:
        e = edits.get(l.name)
        if e is None:
            continue
        if e.get("item"):
            route = ("Item-based", e["item"], frappe.db.get_value("QBO Item", e["item"], "item_name"), None, None)
        elif e.get("account"):
            route = ("Account-based", None, None, e["account"], frappe.db.get_value("QBO Account", e["account"], "fully_qualified_name"))
        else:
            route = (None, None, None, None, None)
        l.routing_kind, l.qbo_item_override, l.qbo_item_name, l.qbo_account_override, l.qbo_account_name = route
        l.qbo_taxcode_override = e.get("taxcode") or None
    if int(changes.get("add_charges") or 0) and rules.is_import(doc.get("custom_purchase_invoice_type")):
        have = [{"description": l.description, "amount": l.amount} for l in row.lines]
        for c in desk.missing_charges(desk.expected_charges([t.as_dict() for t in doc.taxes]), have):
            acc = desk.suggested_account(c["key"])
            acc = acc if acc and frappe.db.exists("QBO Account", acc) else None
            row.append("lines", {"line_idx": len(row.lines) + 1, "description": desk.CHARGE + c["key"], "qty": 1, "rate": c["amount"],
                                 "amount": c["amount"], "routing_kind": "Account-based", "qbo_account_override": acc,
                                 "qbo_account_name": frappe.db.get_value("QBO Account", acc, "fully_qualified_name") if acc else None,
                                 "qbo_taxcode_override": desk.NO_VAT_CODE})
    row.save()
    return _review(doc, row)


@frappe.whitelist(methods=["POST"])
def push(name, date_reviewed=0):
    """Send the bill. The bill-date rule against KRA's date and the mapping checks still run on the way out."""
    doc = _load(name)
    row = _open_row(doc)
    found = _review(doc, row)
    if not found["ready"]:
        frappe.throw("<br>".join("%s: %s" % (c["label"], c["why"]) for c in found["checks"] if not c["ok"]), title=_("Not ready for QuickBooks"))
    if row.docstatus == 1:
        sent = frappe.get_attr("vcl_compass.api.qbo_push.call")("/push", {"queue_name": row.name, "date_reviewed": date_reviewed})
        if not (sent.get("ok") or sent.get("started")):
            frappe.throw(sent.get("error") or sent.get("stdout_tail") or _("The QuickBooks runner did not answer."))
    else:
        if row.category == "BLOCKED":
            # It was blocked for a missing mapping, and every line and the vendor are chosen now.
            row.category, row.block_reason = "NEW", None
            row.save()
        frappe.get_attr("vcl_compass.api.qbo_push.submit_row")(row.name, date_reviewed=date_reviewed)
    return _summary(frappe.get_doc(PI, name))
