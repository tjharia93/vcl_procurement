"""Check a purchase invoice on KRA iTax, keep KRA's figures, and chase the ones not confirmed (Tanuj, 24/12/2026).

`check` is the Desk button "Check on iTax". Unlike pi.kra_check (the Compass push review, which only shows KRA's
answer) it saves KRA's VAT and total on the invoice, on a submitted one too. `unconfirmed` feeds the report
"Unconfirmed iTax Amounts" and the Monday email.
"""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from vcl_procurement.api import itax_rules, rules

PI = "Purchase Invoice"
TAXES = "Purchase Taxes and Charges"
CHECK_SECONDS = 25          # a person is waiting; eTIMS often needs a second or third attempt
EMAIL_ROWS = 60
ROLES = {"Purchase User", "Purchase Manager", "Accounts User", "Accounts Manager", "System Manager"}
FIELDS = ["name", "docstatus", "supplier", "supplier_name", "bill_no", "bill_date", "posting_date", "base_grand_total",
          "is_return", "custom_purchase_invoice_type", "custom_kra_cuin_exempt", "custom_kra_pending_verification",
          "custom_kra_recheck", "custom_kra_tax_amount", "custom_kra_total_amount", "custom_qbo_bill_id",
          "custom_itax_result", "custom_itax_checked_on"]


def _assert_role():
    if not (ROLES & set(frappe.get_roles())):
        frappe.throw(_("The iTax check is for purchasing and accounts."), frappe.PermissionError)


def state(doc):
    """What is known about one invoice now, without asking KRA."""
    vat, total = itax_rules.our_amounts(doc.get("base_grand_total"), doc.get("taxes"))
    return {"status": itax_rules.status(doc, vat, total), "vat": vat, "total": total,
            "kra_vat": flt(doc.get("custom_kra_tax_amount")), "kra_total": flt(doc.get("custom_kra_total_amount")),
            "kra_supplier": doc.get("custom_kra_supplier_name"),
            "checked_on": str(doc.get("custom_itax_checked_on") or "") or None}


def store(name, kra):
    """Keep KRA's answer. A silent KRA never wipes figures an earlier check brought back. Returns the values written."""
    values = {"custom_itax_checked_on": now_datetime()}
    if (kra or {}).get("valid"):
        values.update({
            "custom_kra_supplier_name": kra.get("supplier_name") or "",
            "custom_kra_invoice_number": kra.get("trader_system_inv_no") or "",
            "custom_kra_tax_amount": abs(flt(kra.get("tax_amt"))),
            "custom_kra_total_amount": abs(flt(kra.get("total_inv_amt"))),
            "custom_kra_pending_verification": 0,
            "custom_itax_result": itax_rules.CONFIRMED if kra.get("is_vcl_buyer") else itax_rules.WRONG_BUYER,
        })
    elif rules.kra_is_transient(kra):
        values["custom_itax_result"] = itax_rules.NO_ANSWER
        if frappe.db.get_value(PI, name, "custom_itax_result") == itax_rules.WRONG_BUYER:
            values.pop("custom_itax_result")
    else:
        values["custom_itax_result"] = itax_rules.NOT_FOUND
    frappe.db.set_value(PI, name, values, update_modified=False)
    return values


@frappe.whitelist(methods=["POST"])
def check(name):
    """Ask KRA about this invoice now, save what it says, and return both sides."""
    from vcl_procurement.api import kra_recheck, pi

    _assert_role()
    doc = frappe.get_doc(PI, name)
    doc.check_permission("read")
    if doc.docstatus == 2:
        frappe.throw(_("This invoice is cancelled."))
    before = state(doc)
    if before["status"] in (itax_rules.NOT_NEEDED, itax_rules.NO_NUMBER):
        return {**before, "asked": False}
    kra = pi._kra_lookup(doc.bill_no.strip(), deadline=CHECK_SECONDS)
    if kra is None:
        frappe.throw(_("The KRA lookup app is not installed on this site."))
    store(name, kra)
    # A silent KRA puts the invoice in the existing 06:30 re-check, unless its figures are already confirmed.
    if not (rules.kra_is_transient(kra) and before["status"] == itax_rules.CONFIRMED):
        kra_recheck.note_live_lookup(doc, kra, CHECK_SECONDS)
    doc.reload()
    after = state(doc)
    if after["status"] != before["status"]:
        doc.add_comment("Info", _("iTax check: {0}. KRA VAT {1}, total {2}.").format(
            after["status"], frappe.format_value(after["kra_vat"], "Currency"), frappe.format_value(after["kra_total"], "Currency")))
    return {**after, "asked": True, "answered": not rules.kra_is_transient(kra), "error": kra.get("error"),
            "buyer": kra.get("buyer_name"), "buyer_pin": kra.get("buyer_pin"), "kra_date": kra.get("inv_date")}


def unconfirmed(from_date=None, to_date=None, drafts=1, user_permissions=False):
    """Every purchase invoice whose iTax amount is not confirmed, the most urgent reason first, then the largest VAT."""
    from_date = from_date or frappe.db.get_single_value("QBO Sync Settings", "earliest_posting_date") or "2026-04-01"
    filters = [["docstatus", "<" if int(drafts or 0) else "=", 2 if int(drafts or 0) else 1],
               ["posting_date", ">=", from_date], ["custom_kra_cuin_exempt", "=", 0],
               ["custom_purchase_invoice_type", "not in", list(itax_rules.NOT_ON_ITAX)]]
    if to_date:
        filters.append(["posting_date", "<=", to_date])
    # The report runs as the person reading it; the weekly email runs as the system.
    read = frappe.get_list if user_permissions else frappe.get_all
    invoices = read(PI, filters=filters, fields=FIELDS, limit_page_length=0)
    taxes = {}
    if invoices:
        for t in frappe.get_all(TAXES, filters={"parenttype": PI, "parent": ["in", [i.name for i in invoices]]},
                                fields=["parent", "account_head", "add_deduct_tax", "base_tax_amount", "is_tax_withholding_account"],
                                parent_doctype=PI, limit_page_length=0):
            taxes.setdefault(t.parent, []).append(t)
    rows = []
    for i in invoices:
        vat, total = itax_rules.our_amounts(i.base_grand_total, taxes.get(i.name))
        reason = itax_rules.status(i, vat, total)
        if reason in (itax_rules.CONFIRMED, itax_rules.NOT_NEEDED):
            continue
        has = bool(flt(i.custom_kra_total_amount) or flt(i.custom_kra_tax_amount))
        rows.append(frappe._dict(
            invoice=i.name, supplier=i.supplier, supplier_name=i.supplier_name, bill_no=i.bill_no, bill_date=i.bill_date,
            state="Draft" if i.docstatus == 0 else "Submitted", reason=reason, vat=vat, total=total,
            kra_vat=flt(i.custom_kra_tax_amount) if has else None, kra_total=flt(i.custom_kra_total_amount) if has else None,
            difference=round(vat - flt(i.custom_kra_tax_amount), 2) if has else None,
            checked_on=i.custom_itax_checked_on, qbo_bill=i.custom_qbo_bill_id))
    order = {r: n for n, r in enumerate(itax_rules.REASONS)}
    return sorted(rows, key=lambda r: (order.get(r.reason, 99), -r.vat, r.invoice))


def build_email(rows):
    esc, link, money = frappe.utils.escape_html, frappe.utils.get_url_to_form, lambda v: "" if v is None else "{:,.2f}".format(flt(v))
    td = "<td style='padding:5px 8px;border-bottom:1px solid #e3e6ee'>"
    num = td.replace("style='", "style='text-align:right;white-space:nowrap;")
    head = lambda *names: "<tr style='background:#f1f4fa;text-align:left'>" + "".join("<th style='padding:6px 8px'>%s</th>" % n for n in names) + "</tr>"
    top = "".join("<tr>%s%s</td>%s%d</td>%s%s</td></tr>" % (td, esc(r), num, n, num, money(v)) for r, n, v in itax_rules.summarise(rows))
    body = "".join("<tr>%s<a href='%s'>%s</a></td>%s%s</td>%s%s</td>%s%s</td>%s%s</td>%s%s</td>%s%s</td></tr>" % (
        td, link(PI, r.invoice), esc(r.invoice), td, esc(r.supplier_name or r.supplier or ""), td, esc(r.bill_no or ""),
        td, rules.dmy(r.bill_date), num, money(r.vat), num, money(r.kra_vat), td, esc(r.reason)) for r in rows[:EMAIL_ROWS])
    report = frappe.utils.get_url("/desk/query-report/Unconfirmed%20iTax%20Amounts")
    more = "<p>%d more are in the report.</p>" % (len(rows) - EMAIL_ROWS) if len(rows) > EMAIL_ROWS else ""
    table = "<table style='border-collapse:collapse;font-size:13px'>"
    return ("<p>These purchase invoices have not had their amount confirmed on KRA iTax. Open an invoice and press "
            "<b>Check on iTax</b>, or press <b>Check all on iTax</b> in <a href='%s'>the full report</a>.</p>" % report
            + table + head("Reason", "Invoices", "VAT (KES)") + top + "</table><br>"
            + table + head("Invoice", "Supplier", "KRA number", "Invoice date", "Our VAT", "KRA VAT", "Reason") + body + "</table>" + more)


def weekly_email():
    """Scheduled Mondays 07:30. Sends nothing when every amount is confirmed."""
    rows = unconfirmed()
    if not rows:
        return 0
    frappe.sendmail(recipients=frappe.conf.get("itax_weekly_recipients") or rules.KRA_RECHECK_RECIPIENTS,
                    subject="iTax amounts not confirmed: %d purchase invoice%s" % (len(rows), "" if len(rows) == 1 else "s"),
                    message=build_email(rows))
    return len(rows)
