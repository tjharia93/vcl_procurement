"""Two Purchase Invoice fields for the iTax check (custom_itax_result, custom_itax_checked_on), and the end of the
copies that ran on the Desk before this app was deployed (desk/, 24/12/2026). Idempotent."""

import frappe

from vcl_procurement.setup_fields import ensure_fields

# Made on the live Desk from desk/. The app now does the same work, so running both would show each button and send each email twice.
DESK_COPIES = [("Client Script", "VCL iTax and QuickBooks - Purchase Invoice", {"enabled": 0}),
               ("Client Script", "VCL iTax and QuickBooks - Purchase Order", {"enabled": 0}),
               ("Server Script", "VCL Purchase Checks", {"disabled": 1}),
               ("Auto Email Report", "Unconfirmed iTax Amounts", {"enabled": 0})]
REPORT = "Unconfirmed iTax Amounts"


def execute():
    ensure_fields()
    for doctype, name, off in DESK_COPIES:
        if frappe.db.exists(doctype, name):
            frappe.db.set_value(doctype, name, off)
    # The Desk report has the same name and is newer than the app's file, so a migrate alone would keep the old one.
    if frappe.db.get_value("Report", REPORT, "is_standard") == "No":
        frappe.delete_doc("Report", REPORT, force=True, ignore_permissions=True)
    frappe.reload_doc("qbo_sync", "report", "unconfirmed_itax_amounts", force=True)
    frappe.clear_cache()
