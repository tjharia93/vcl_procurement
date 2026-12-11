"""/receive: scan ink and chemical containers in against a Purchase Order. Signed-in users only.

Opened from the QR on the receiving note (?po=PO) or on a container label (?c=VCL-IC-...).
The page calls vcl_procurement.container_receive; it posts no stock.
"""
from urllib.parse import urlencode
import frappe

no_cache = 1


def get_context(context):
    if frappe.session.user == 'Guest':
        args = {k: v for k, v in frappe.form_dict.items() if k in ('po', 'c')}
        target = '/receive' + ('?' + urlencode(args) if args else '')
        frappe.local.flags.redirect_location = '/login?' + urlencode({'redirect-to': target})
        raise frappe.Redirect
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.no_cache = 1
    return context
