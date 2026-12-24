app_name = "vcl_procurement"
app_title = "VCL Procurement"
app_publisher = "VCL"
app_description = "VCL Procurement App - Phase 1: Purchase Invoice sync from ERPNext to QuickBooks Online via per-line Item/Account routing, with human approval queue and drift detection."
app_email = "info@vcl.co.tz"
app_license = "MIT"
required_apps = ["frappe", "erpnext"]

# Document Events
# ----------------
doc_events = {
    "Purchase Invoice": {
        # An import invoice cannot be submitted until the KRA details are in - on the
        # server, so the Desk and any script are held to it as well as the screen.
        # A list, not two keys: a repeated dict key keeps only the last, which had silently
        # dropped the KRA gate.
        "before_submit": [
            "vcl_procurement.api.pi.gate_before_submit",
            "vcl_procurement.api.acd.require_acd_before_submit",
        ],
        "on_submit": "vcl_procurement.api.staging.on_submit_purchase_invoice",
        "on_cancel": "vcl_procurement.api.staging.on_cancel_purchase_invoice",
    },
    # A margin left on a PO line is re-applied on top of the base the next time
    # anyone edits it, which is how Labchem was ordered at 280 against a quote
    # of 250 on 4 Sep 2026. `rate` is made authoritative on every save.
    "Purchase Order": {
        "validate": "vcl_procurement.api.po_price_guard.normalise_line_prices",
    },
    # An import order's goods are not received until its invoice is submitted on the KRA customs
    # entry, so stock arrives at the customs rate. Off unless site config vcl_import_customs_entry is 1.
    "Purchase Receipt": {
        "before_submit": "vcl_procurement.api.import_costs.lock_before_submit",
    },
    # Existing tagged stock (Phase S): a unit linked to a draft opening or transfer
    # follows that voucher's submit, cancel or deletion, whoever does it in Desk.
    "Stock Reconciliation": {
        "on_submit": "vcl_procurement.existing_stock.on_voucher_change",
        "on_cancel": "vcl_procurement.existing_stock.on_voucher_change",
        "on_trash": "vcl_procurement.existing_stock.on_voucher_change",
    },
    "Stock Entry": {
        "on_submit": "vcl_procurement.existing_stock.on_voucher_change",
        "on_cancel": "vcl_procurement.existing_stock.on_voucher_change",
        "on_trash": "vcl_procurement.existing_stock.on_voucher_change",
    },
}

# Fixtures
# --------
fixtures = [
    {
        "doctype": "Custom Field",
        "filters": [
            ["dt", "=", "Purchase Invoice"],
            [
                "fieldname",
                "in",
                [
                    "custom_qbo_bill_id",
                    "custom_qbo_synced_at",
                    "custom_qbo_sync_status",
                ],
            ],
        ],
    }
]

# VCL Stock app (installed from Chrome): serves /stock.webmanifest and /stock-sw.js, and gives
# Desk pages opened inside the installed app a way back to /stock-app.
page_renderer = ["vcl_procurement.stock_app.StockAppFiles"]
app_include_js = ["/assets/vcl_procurement/js/stock_app_nav.js"]

# "Check on iTax" and "Send to QuickBooks" on the Desk forms (api/itax.py, api/qbo_desk.py)
doctype_js = {"Purchase Invoice": "public/js/purchase_checks.js", "Purchase Order": "public/js/purchase_checks.js"}

# Installation
# ------------
after_install = "vcl_procurement.install.after_install"

# Native Purchase Invoice print formats use the same authorized, price-free reel register.
jinja = {"methods": ["vcl_procurement.reel_intake.reel_print_html",
    "vcl_procurement.reel_identity_print.reel_identity_native",
    "vcl_procurement.bundle_registration.bundle_native_print",
    "vcl_procurement.container_tracking.container_native_print",
    "vcl_procurement.container_receive.receiving_qr"]}

# Scheduled Tasks
# ----------------
scheduler_events = {
    "cron": {
        # Mondays 07:00: chase import invoices that still have no ACD reference code
        "0 7 * * 1": ["vcl_procurement.api.acd.monday_reminder"],
        # Mondays 07:30: the purchase invoices whose amount is not confirmed on iTax
        "30 7 * * 1": ["vcl_procurement.api.itax.weekly_email"],
        # every morning 06:30: look again at invoices whose KRA lookup did not answer in time
        "30 6 * * *": ["vcl_procurement.api.kra_recheck.run"],
        # every 15 minutes: say so when a submitted queue row has waited over 30 min for the box to push it
        "*/15 * * * *": ["vcl_procurement.api.push_watch.alert_stuck_push_rows"],
    },
}
