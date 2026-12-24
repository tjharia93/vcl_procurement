"""Purchase invoices whose amount is not confirmed on KRA iTax. The rows and the reasons come from api/itax.py."""

from frappe import _

from vcl_procurement.api import itax


def execute(filters=None):
    filters = filters or {}
    rows = itax.unconfirmed(filters.get("from_date"), filters.get("to_date"), filters.get("drafts", 1), user_permissions=True)
    if filters.get("reason"):
        rows = [r for r in rows if r.reason == filters["reason"]]
    summary = [
        {"label": _("Invoices not confirmed"), "value": len(rows), "datatype": "Int", "indicator": "Orange" if rows else "Green"},
        {"label": _("VAT on them (KES)"), "value": sum(r.vat for r in rows), "datatype": "Currency", "currency": "KES"},
    ]
    return columns(), rows, None, None, summary


def columns():
    def col(field, label, kind="Data", width=120, **more):
        return {"fieldname": field, "label": _(label), "fieldtype": kind, "width": width, **more}
    money = {"options": "Company:company:default_currency"}
    return [
        col("invoice", "Invoice", "Link", 165, options="Purchase Invoice"), col("supplier_name", "Supplier", width=210),
        col("reason", "Why", width=190), col("bill_no", "KRA number", width=180), col("bill_date", "Invoice date", "Date", 105),
        col("vat", "Our VAT", "Currency", 115, **money), col("kra_vat", "KRA VAT", "Currency", 115, **money),
        col("difference", "VAT difference", "Currency", 115, **money), col("total", "Our total", "Currency", 125, **money),
        col("kra_total", "KRA total", "Currency", 125, **money), col("state", "Status", width=90),
        col("checked_on", "Last checked", "Datetime", 150), col("qbo_bill", "QuickBooks bill", width=115),
    ]
