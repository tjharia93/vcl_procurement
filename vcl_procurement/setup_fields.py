"""Custom Fields the purchasing screens depend on.

Created live on 29 Sep 2026 while the screens were prototyped at /purchasing-dev.
This module makes them reproducible: the patch and after_install both call
`ensure_fields()`, which is idempotent and never touches an existing field.

Both are needed because installing an app stamps every patch as done WITHOUT
running it (frappe/installer.py set_all_patches_as_completed), so a patch alone
would leave a fresh site without the fields.
"""

import frappe

FIELDS = [
    {
        "dt": "Purchase Invoice",
        "fieldname": "custom_kra_entry_date",
        "label": "KRA Customs Entry Date",
        "fieldtype": "Date",
        "insert_after": "custom_kra_import_number",
        "description": ("Date of the KRA customs entry. Used for VAT, so it is also the ledger "
                        "posting date. Payment due date still runs from the supplier invoice date."),
    },
    {
        "dt": "Purchase Invoice",
        "fieldname": "custom_file_number",
        "label": "File Number",
        "fieldtype": "Data",
        "read_only": 1,
        "insert_after": "custom_proforma_invoice_number_importation_link",
        "description": "Filled from the linked Purchase Order. Not edited here.",
    },
    {
        "dt": "Purchase Invoice",
        "fieldname": "custom_supplier_reference_no",
        "label": "Supplier Reference No",
        "fieldtype": "Data",
        "allow_on_submit": 1,
        "in_standard_filter": 1,
        "search_index": 1,
        "insert_after": "bill_date",
        "description": ("The supplier's own reference for this invoice (order, delivery or account reference), "
                        "separate from the supplier invoice number."),
    },
    {
        "dt": "Purchase Invoice",
        "fieldname": "custom_acd_reference_code",
        "label": "ACD Reference Code",
        "fieldtype": "Data",
        "allow_on_submit": 1,
        "insert_after": "custom_number_of_days_free",
        "description": ("Advance Cargo Declaration reference. Required before an Importation invoice is "
                        "submitted; chased by email every Monday until the container lands."),
    },
    {
        "dt": "Purchase Invoice",
        "fieldname": "custom_export_entry_received",
        "label": "Export Entry Received",
        "fieldtype": "Check",
        "allow_on_submit": 1,
        "insert_after": "custom_acd_reference_code",
        "description": "Ticked when the supplier's export entry has been received.",
    },
]

# KRA lookups that did not answer in 15 seconds wait here for the daily re-check (api/kra_recheck.py).
FIELDS += [
    {"dt": "Purchase Invoice", "fieldname": "custom_kra_recheck", "label": "KRA daily re-check", "fieldtype": "Select",
     "options": "\nPending\nVerified\nMismatch\nFailed", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "bill_no",
     "description": "Pending: KRA did not answer in 15 seconds, so it is checked again each morning."},
    {"dt": "Purchase Invoice", "fieldname": "custom_kra_recheck_tries", "label": "KRA re-check passes", "fieldtype": "Int",
     "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "custom_kra_recheck"},
]

# What the last "Check on iTax" said, and when (api/itax.py). The amounts stay in the custom_kra_* fields.
FIELDS += [
    {"dt": "Purchase Invoice", "fieldname": "custom_itax_result", "label": "iTax check", "fieldtype": "Data",
     "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "custom_kra_invoice_number"},
    {"dt": "Purchase Invoice", "fieldname": "custom_itax_checked_on", "label": "iTax checked on", "fieldtype": "Datetime",
     "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "custom_itax_result"},
]

# Custom Fields on the QBO Bill Push Queue: send an invoice to QuickBooks as an Expense (paid by
# cheque) instead of a Bill, and post a typed VAT amount as its own line with no rate calculation.
_Q = "QBO Bill Push Queue"
FIELDS += [
    {"dt": _Q, "fieldname": "qbo_txn_type", "label": "Send to QuickBooks as", "fieldtype": "Select",
     "options": "Bill\nExpense", "default": "Bill", "allow_on_submit": 1, "insert_after": "qbo_memo"},
    {"dt": _Q, "fieldname": "pay_bank_account", "label": "Paying bank account (QBO id)", "fieldtype": "Data", "allow_on_submit": 1, "insert_after": "qbo_txn_type"},
    {"dt": _Q, "fieldname": "pay_bank_name", "label": "Paying bank account", "fieldtype": "Data", "allow_on_submit": 1, "insert_after": "pay_bank_account"},
    {"dt": _Q, "fieldname": "pay_cheque_no", "label": "Cheque number", "fieldtype": "Data", "allow_on_submit": 1, "insert_after": "pay_bank_name"},
    {"dt": _Q, "fieldname": "pay_amount", "label": "Cheque amount (KES)", "fieldtype": "Currency", "allow_on_submit": 1, "insert_after": "pay_cheque_no"},
    {"dt": _Q, "fieldname": "pay_date", "label": "Cheque date", "fieldtype": "Date", "allow_on_submit": 1, "insert_after": "pay_amount"},
    {"dt": _Q, "fieldname": "vat_line_manual", "label": "VAT as its own line (typed amount)", "fieldtype": "Check", "allow_on_submit": 1, "insert_after": "pay_date"},
    {"dt": _Q, "fieldname": "vat_line_account", "label": "VAT account (QBO id)", "fieldtype": "Data", "allow_on_submit": 1, "insert_after": "vat_line_manual"},
    {"dt": _Q, "fieldname": "vat_line_account_name", "label": "VAT account", "fieldtype": "Data", "allow_on_submit": 1, "insert_after": "vat_line_account"},
    {"dt": _Q, "fieldname": "vat_line_amount", "label": "VAT amount (KES)", "fieldtype": "Currency", "allow_on_submit": 1, "insert_after": "vat_line_account_name"},
]

# Import costs (api/import_costs.py): the KRA customs entry and the container deposit recovery are
# Journal Entries that name their importation invoice, so the screen and the reports can find them.
FIELDS += [
    {"dt": "Journal Entry", "fieldname": "custom_import_invoice", "label": "Import Invoice", "fieldtype": "Link",
     "options": "Purchase Invoice", "read_only": 1, "no_copy": 1, "search_index": 1, "insert_after": "user_remark",
     "description": "The importation invoice this entry belongs to. Set by the import costs screen."},
    {"dt": "Journal Entry", "fieldname": "custom_import_entry_kind", "label": "Import Entry Kind", "fieldtype": "Select",
     "options": "\nCustoms entry\nDeposit recovery", "read_only": 1, "no_copy": 1, "insert_after": "custom_import_invoice"},
    {"dt": "Journal Entry", "fieldname": "custom_customs_entry_no", "label": "KRA Customs Entry No", "fieldtype": "Data",
     "read_only": 1, "no_copy": 1, "search_index": 1, "in_standard_filter": 1, "insert_after": "custom_import_entry_kind",
     "description": "Shown against import VAT in VAT reporting."},
    {"dt": "Purchase Invoice", "fieldname": "custom_customs_exchange_rate", "label": "Customs Exchange Rate", "fieldtype": "Float",
     "precision": "6", "read_only": 1, "no_copy": 1, "insert_after": "custom_kra_entry_date",
     "description": "The exchange rate on the KRA customs entry. The invoice is booked at this rate."},
    {"dt": "Purchase Invoice", "fieldname": "custom_customs_journal_entry", "label": "Customs Journal Entry", "fieldtype": "Link",
     "options": "Journal Entry", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "custom_customs_exchange_rate"},
]


# Bill Upload: every invoice made from a batch points back to it (and shows under the batch's Connections).
FIELDS += [
    {"dt": "Purchase Invoice", "fieldname": "custom_bill_upload_batch", "label": "Bill Upload Batch", "fieldtype": "Link",
     "options": "Bill Upload Batch", "read_only": 1, "no_copy": 1, "search_index": 1, "insert_after": "custom_supplier_reference_no",
     "description": "The Bill Upload batch this invoice was created from."},
]


def ensure_fields():
    """Create any missing field. Returns the fieldnames it created."""
    made = []
    for spec in FIELDS:
        if frappe.db.exists("Custom Field", {"dt": spec["dt"], "fieldname": spec["fieldname"]}):
            continue
        frappe.get_doc({"doctype": "Custom Field", **spec}).insert(ignore_permissions=True)
        made.append(spec["fieldname"])
    return made
