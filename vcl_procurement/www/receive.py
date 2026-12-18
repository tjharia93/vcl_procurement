"""/receive: scan ink and chemical containers in against a Purchase Order. Signed-in users only.
Once a tin has arrived its label opens the Ink scan page (/app/ink-scan/<ID>) instead.

Opened from the QR on the receiving note (?po=PO) or on a container label (?c=VCL-IC-...).
The page calls vcl_procurement.container_receive; it posts no stock.
"""
from urllib.parse import urlencode
import frappe

no_cache = 1


def scan_target(code):
    """Tin labels carry /receive?c=ID. A tin still to be received opens this page; once it has
    arrived (or it is a counted tin), the same label opens the Ink scan page for that tin."""
    if not code:
        return None
    from vcl_procurement.ink_scan_core import tin_id
    tid = tin_id(code)
    if not tid:
        return None
    if frappe.db.exists('Stock Container', tid):
        if frappe.db.get_value('Stock Container', tid, 'status') in ('Expected', 'On hold'):
            return None
    elif not frappe.db.exists('Physical Stock Unit', tid):
        return None
    if not frappe.db.exists('Page', 'ink-scan'):
        return None
    return '/app/ink-scan/' + tid


def get_context(context):
    if frappe.session.user == 'Guest':
        args = {k: v for k, v in frappe.form_dict.items() if k in ('po', 'c')}
        target = '/receive' + ('?' + urlencode(args) if args else '')
        frappe.local.flags.redirect_location = '/login?' + urlencode({'redirect-to': target})
        raise frappe.Redirect
    target = scan_target(frappe.form_dict.get('c'))
    if target:
        frappe.local.flags.redirect_location = target
        raise frappe.Redirect
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.no_cache = 1


def scan_target(code):
    """Tin labels carry /receive?c=ID. A tin still to be received opens this page; once it has
    arrived (or it is a counted tin), the same label opens the Ink scan page for that tin."""
    if not code:
        return None
    from vcl_procurement.ink_scan_core import tin_id
    tid = tin_id(code)
    if not tid:
        return None
    if frappe.db.exists('Stock Container', tid):
        if frappe.db.get_value('Stock Container', tid, 'status') in ('Expected', 'On hold'):
            return None
    elif not frappe.db.exists('Physical Stock Unit', tid):
        return None
    if not frappe.db.exists('Page', 'ink-scan'):
        return None
    return '/app/ink-scan/' + tid
    return context
