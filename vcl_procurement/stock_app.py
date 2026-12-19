"""VCL Stock app: the site side of the installable phone app (see stock_app_core.py).

Serves /stock.webmanifest and /stock-sw.js through the `page_renderer` hook. Frappe's www folder
won't serve .js or .json files, and a service worker must sit at the site root for its scope to
cover /scan, /receive and Desk.
"""
import json
import os

import frappe

from . import stock_app_core as core

DESK_PAGES = (core.INK_SCAN_PAGE, core.INK_COUNT_PAGE)
SW_FILE = os.path.join(os.path.dirname(__file__), 'public', 'js', 'stock_sw.js')


def user_access(user=None):
    """(roles, page_roles, desk, weigh) for the signed-in user, as stock_app_core expects them."""
    user = user or frappe.session.user
    roles = frappe.get_roles(user)
    desk = frappe.db.get_value('User', user, 'user_type') == 'System User'
    page_roles = {p: [] for p in frappe.get_all('Page', filters={'name': ['in', DESK_PAGES]}, pluck='name')}
    for r in frappe.get_all('Has Role', filters={'parenttype': 'Page', 'parent': ['in', DESK_PAGES]},
                            fields=['parent', 'role']):
        page_roles.setdefault(r.parent, []).append(r.role)
    weigh = 'production_log' in frappe.get_installed_apps()
    return roles, page_roles, desk, weigh


class StockAppFiles:
    """Renders the two root files of the app. Anything else falls through to Frappe."""
    FILES = {'stock.webmanifest', 'stock-sw.js'}

    def __init__(self, path=None, http_status_code=None):
        if path is None:
            path = frappe.local.request.path
        self.path = (path or '').strip('/ ')
        self.http_status_code = http_status_code or 200

    def can_render(self):
        return self.path in self.FILES

    def render(self):
        from werkzeug.wrappers import Response

        if self.path == 'stock.webmanifest':
            body, mimetype = json.dumps(core.manifest(), indent=1), 'application/manifest+json'
        else:
            with open(SW_FILE, encoding='utf-8') as f:
                body, mimetype = f.read(), 'text/javascript'
        response = Response(body, status=200, mimetype=mimetype)
        # The browser checks the worker for updates itself; never let a proxy pin an old one.
        response.headers['Cache-Control'] = 'no-cache'
        return response
