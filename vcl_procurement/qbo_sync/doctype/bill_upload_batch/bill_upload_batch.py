"""Bill Upload Batch: supplier bills and credit notes entered as table rows, created as Purchase Invoices in one go.

The Excel-template replacement. Supplier, Item, Account and Cost Center are Link fields, so every pick-list
reads ERPNext live. A row becomes one Purchase Invoice; a Credit Note row becomes a Debit Note (Purchase
Invoice with Is Return, quantities negative).

Safety:
- A row that already has a Purchase Invoice is never posted again.
- Before creating, a non-cancelled invoice with the same supplier, bill number and type is looked for; if
  one exists the row is linked to it instead of making a duplicate.
- Each row runs inside its own savepoint, so a failure is recorded on that row and the others carry on.
"""

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cstr, flt, getdate, strip_html

from vcl_procurement.api import bill_upload_rules as R

CREDIT = R.CREDIT


class BillUploadBatch(Document):
    def validate(self):
        for row in self.rows:
            row.qty = flt(row.qty) or 1
            row.amount = flt(row.qty * flt(row.rate), 2)
            if row.due_date and row.posting_date and getdate(row.due_date) < getdate(row.posting_date):
                frappe.throw(_("Row {0}: Due Date is before Posting Date.").format(row.idx))
        self._totals()

    def _totals(self):
        bills = [r for r in self.rows if r.entry_type != CREDIT]
        credits = [r for r in self.rows if r.entry_type == CREDIT]
        self.total_bills = sum(flt(r.amount) for r in bills)
        self.total_credits = sum(flt(r.amount) for r in credits)
        self.bill_count, self.credit_count = len(bills), len(credits)
        self.net_total = flt(self.total_bills - self.total_credits, 2)
        self.created_count = sum(1 for r in self.rows if r.purchase_invoice)
        self.failed_count = sum(1 for r in self.rows if not r.purchase_invoice and (r.result or "").startswith("Failed"))

    @frappe.whitelist()
    def create_bills(self):
        """Make a Purchase Invoice for every ticked row that has none yet. Returns a count summary."""
        self.check_permission("write")
        if not frappe.has_permission("Purchase Invoice", "create"):
            frappe.throw(_("You are not allowed to create Purchase Invoices."))
        self.save()     # totals and row checks first; a bad Link stops here, before anything posts

        made = linked = failed = skipped = 0
        for row in self.rows:
            if not row.post or row.purchase_invoice:
                skipped += 1
                continue
            existing = _existing_invoice(row)
            if existing:
                row.purchase_invoice = existing
                row.result = f"Already in ERPNext as {existing}; not created again."
                linked += 1
                continue
            frappe.db.savepoint("bill_upload_row")
            try:
                pi = self._make_invoice(row)
                row.purchase_invoice = pi.name
                row.result = f"Created {pi.name} ({'submitted' if pi.docstatus == 1 else 'draft'}), {pi.currency} {pi.grand_total:,.2f}"
                made += 1
            except Exception as e:
                frappe.db.rollback(save_point="bill_upload_row")
                row.result = "Failed: " + _error_text(e)
                failed += 1
            frappe.clear_messages()   # one row's validation messages must not pop up as the batch's

        self._totals()
        self.save()
        return {"created": made, "linked": linked, "failed": failed, "skipped": skipped}

    def _make_invoice(self, row):
        is_credit = row.entry_type == CREDIT
        sign = -1 if is_credit else 1
        cost_center = row.cost_center or self.default_cost_center
        item = {
            "item_code": row.item_code,
            "qty": sign * (flt(row.qty) or 1),
            "rate": flt(row.rate),
        }
        if row.description:
            item["description"] = row.description
        if row.expense_account:
            item["expense_account"] = row.expense_account
        if cost_center:
            item["cost_center"] = cost_center

        pi = frappe.new_doc("Purchase Invoice")
        pi.update({
            "company": self.company,
            "supplier": row.supplier,
            "posting_date": row.posting_date,
            "set_posting_time": 1,
            "bill_no": row.bill_no,
            "bill_date": row.posting_date,
            "is_return": 1 if is_credit else 0,
            "update_stock": 0,
            "custom_bill_upload_batch": self.name,
            "remarks": f"{row.entry_type} from Bill Upload {self.name} ({self.batch_reference}), row {row.idx}",
        })
        if pi.meta.has_field("custom_purchase_invoice_type"):
            pi.custom_purchase_invoice_type = self.invoice_type
        if row.currency:
            pi.currency = row.currency
        if row.due_date and not is_credit:
            pi.due_date = row.due_date
        pi.append("items", item)
        pi.set_missing_values()
        if row.due_date and not is_credit:   # set_missing_values recomputes it from terms; the row wins
            pi.due_date = row.due_date
        pi.insert()
        if self.post_as == "Submitted":
            pi.submit()
        return pi


def _existing_invoice(row):
    """A live invoice already holding this supplier bill number, so a re-run never doubles it."""
    if not (row.bill_no or "").strip():
        return None
    return frappe.db.get_value("Purchase Invoice", {
        "supplier": row.supplier,
        "bill_no": row.bill_no.strip(),
        "is_return": 1 if row.entry_type == CREDIT else 0,
        "docstatus": ["<", 2],
    }, "name")


def _error_text(e):
    msg = cstr(getattr(e, "message", None) or e) or e.__class__.__name__
    return re.sub(r"\s+", " ", strip_html(msg)).strip()[:500]


# --- pasting rows from Excel ---------------------------------------------------------------------

@frappe.whitelist()
def resolve_rows(company, text):
    """Turn text pasted from Excel (tab-separated, first line = headers) into rows for the table.

    Names are matched to ERPNext case-insensitively; anything not found is left blank on the row and
    reported, so the person picks it from the dropdown. Nothing is saved here.
    """
    frappe.has_permission("Bill Upload Batch", "create", throw=True)
    lines = R.split_lines(text)
    if len(lines) < 2:
        frappe.throw(_("Paste the header row and at least one data row."))
    col = R.map_columns(lines[0])
    if "supplier" not in col:
        frappe.throw(_("No Supplier (or Vendor) column found in the header row: {0}").format(lines[0]))

    lookups = _Lookups(company)
    finders = (("supplier", "supplier", lookups.supplier), ("item_code", "item", lookups.item),
               ("expense_account", "account", lookups.account), ("cost_center", "cost center", lookups.cost_center),
               ("currency", "currency", lookups.currency))
    rows, problems = [], []
    for n, line in enumerate(lines[1:], start=1):
        row, raw, notes = R.parse_line(line.split("\t"), col)
        for f, label, fn in finders:
            if raw[f]:
                row[f] = fn(raw[f])
                if not row[f]:
                    notes.append(f"{label} '{raw[f]}' not in ERPNext")
        if row.get("item_code") and not row.get("expense_account"):
            row["expense_account"] = lookups.item_account(row["item_code"])
        if notes:
            row["post"] = 0
            row["result"] = "Check: " + "; ".join(notes)
            problems.append(f"Line {n}: " + "; ".join(notes))
        rows.append(row)

    headers = lines[0].split("\t")
    return {"rows": rows, "problems": problems, "columns": {f: headers[i] for f, i in col.items()}}


class _Lookups:
    """Case-insensitive name lookups, loaded once per paste."""

    def __init__(self, company):
        self.company = company
        self._cache = {}

    def _index(self, key, doctype, fields, filters=None):
        if key not in self._cache:
            idx = {}
            for r in frappe.get_all(doctype, filters=filters or {}, fields=["name"] + fields):
                for v in [r.name] + [r.get(f) for f in fields]:
                    if v:
                        idx.setdefault(R.key(v), r.name)
            self._cache[key] = idx
        return self._cache[key]

    def supplier(self, v):
        return self._index("s", "Supplier", ["supplier_name"], {"disabled": 0}).get(R.key(v))

    def item(self, v):
        hit = self._index("i", "Item", ["item_name"], {"disabled": 0}).get(R.key(v))
        if hit:
            return hit
        # a QuickBooks product name, through the approved QBO item map
        qbo = frappe.db.get_value("QBO Item", {"item_name": R.norm(v)}, "name")
        if qbo:
            return frappe.db.get_value("QBO Item Map", {"qbo_item": qbo, "approved": 1}, "erp_item_code")
        return None

    def account(self, v):
        idx = self._index("a", "Account", ["account_name", "account_number"],
                          {"company": self.company, "is_group": 0, "disabled": 0})
        for k in R.account_candidates(v):   # as written, "5114.1 Bond Insurance", or a QBO "Parent:Child" path
            if k in idx:
                return idx[k]
        return None

    def cost_center(self, v):
        return self._index("c", "Cost Center", ["cost_center_name"],
                           {"company": self.company, "is_group": 0, "disabled": 0}).get(R.key(v))

    def currency(self, v):
        return self._index("x", "Currency", [], {"enabled": 1}).get(R.key(v))

    def item_account(self, item_code):
        return frappe.db.get_value("Item Default", {"parent": item_code, "company": self.company},
                                   "expense_account")
