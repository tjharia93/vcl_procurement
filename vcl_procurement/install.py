import frappe


def after_install():
    from vcl_procurement.reels import ensure_reel_fields

    from vcl_procurement.patches.add_ink_room_counter_role import execute as add_ink_room_counter_role
    add_ink_room_counter_role()
    from vcl_procurement.patches.add_ink_issuer_role import execute as add_ink_issuer_role
    add_ink_issuer_role()
    _ensure_settings_doc()
    ensure_reel_fields()
    # A patch alone is not enough here: installing an app stamps its patches as done without running them.
    from vcl_procurement.setup_fields import ensure_fields
    ensure_fields()
    from vcl_procurement.patches.add_reel_print_formats import execute as install_reel_print_formats
    install_reel_print_formats()
    from vcl_procurement.patches.add_bundle_print_formats import execute as install_bundle_print_formats
    install_bundle_print_formats()
    from vcl_procurement.patches.add_inventory_label_formats import execute as install_inventory_label_formats
    install_inventory_label_formats()
    frappe.db.commit()


def _ensure_settings_doc() -> None:
    """Create the QBO Sync Settings Single with safe defaults if missing.

    `staging_enabled` defaults to 0 — admin must explicitly turn it on once
    the cutoff date is confirmed. All submitted PIs on/after the cutoff are
    eligible (no Local/Import filter).
    """
    if frappe.db.exists("DocType", "QBO Sync Settings"):
        doc = frappe.get_single("QBO Sync Settings")
        changed = False
        if not doc.earliest_posting_date:
            doc.earliest_posting_date = "2026-04-01"
            changed = True
        if not doc.assignee_user and frappe.db.exists("User", "tanuj.haria@vimit.com"):
            doc.assignee_user = "tanuj.haria@vimit.com"
            changed = True
        if not doc.auto_push_polling_minutes:
            doc.auto_push_polling_minutes = 5
            changed = True
        if changed:
            doc.save(ignore_permissions=True)
