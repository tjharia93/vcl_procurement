"""Hide ERPNext's stock Purchase Invoice print formats (Tanuj, 09/12/2026).

Purchase Invoice keeps only VCL Reel Labels - 100x70 and VCL PI Container
Receiving Sheet. The site refuses to save a standard format outside developer
mode, so this sets the flag directly on rows that already exist.
To undo: set disabled = 0 on the row.
"""
import frappe

FORMATS = (
    'Purchase Invoice Modern',
    'Purchase Invoice Modern with Images',
    'Purchase Invoice Classic',
    'Purchase Invoice Bordered',
    'Purchase Auditing Voucher',
)


def execute():
    for name in FORMATS:
        if frappe.db.exists('Print Format', name):
            frappe.db.set_value('Print Format', name, 'disabled', 1, update_modified=False)
