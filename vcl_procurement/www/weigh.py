"""/weigh: computer paper cartons weighed off the floor into Finished Goods. Signed-in users only.

The phone version of the VCL app's Weigh screen, for the VCL Stock app. The rules, the standards
and the stock posting all live in production_log (production_floor.stores); this page only calls it.
"""
import frappe

no_cache = 1


def get_context(context):
    if frappe.session.user == 'Guest':
        frappe.local.flags.redirect_location = '/login?redirect-to=/weigh'
        raise frappe.Redirect
    context.has_backend = 'production_log' in frappe.get_installed_apps()
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.no_cache = 1
    return context
