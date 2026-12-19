"""/stock-app: home screen of the VCL Stock app (installed from Chrome, not an APK). Signed-in users only.

/stock-app?go=<tile> (the app's long-press shortcuts) jumps straight to that tile's page when the
user may use it.
"""
import frappe

from vcl_procurement import stock_app, stock_app_core as core

no_cache = 1


def get_context(context):
    if frappe.session.user == 'Guest':
        frappe.local.flags.redirect_location = '/login?redirect-to=/stock-app'
        raise frappe.Redirect
    roles, page_roles, desk, weigh = stock_app.user_access()
    go = core.go_target(frappe.form_dict.get('go'), roles, page_roles, desk, weigh)
    if go:
        frappe.local.flags.redirect_location = go
        raise frappe.Redirect
    context.tiles = core.tiles(roles, page_roles, desk, weigh)
    context.full_name = frappe.utils.get_fullname(frappe.session.user)
    context.no_cache = 1
    return context
