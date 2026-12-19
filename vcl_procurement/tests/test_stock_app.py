"""VCL Stock app (installed from Chrome): tiles, shortcuts, manifest and the root files.

    python3 -m unittest vcl_procurement.tests.test_stock_app
"""
import json
import sys
import types
import unittest

try:
    import werkzeug.wrappers  # noqa: F401  (on a bench, the real one)
except ImportError:  # no bench: just enough of a Response to read back
    class _Response:
        def __init__(self, body, status=200, mimetype=None):
            self.body, self.status_code, self.mimetype, self.headers = body, status, mimetype, {}

        def get_data(self, as_text=False):
            return self.body
    _w = types.ModuleType('werkzeug'); _w.wrappers = types.SimpleNamespace(Response=_Response)
    sys.modules['werkzeug'] = _w; sys.modules['werkzeug.wrappers'] = _w.wrappers

from vcl_procurement.tests.test_reels import frappe
from vcl_procurement import stock_app, stock_app_core as core

COUNT_ROLES = {'ink-room-count': ['Stock Manager', 'System Manager', 'Ink Room Counter', 'Stock User']}


class Tiles(unittest.TestCase):
    def keys(self, roles, pages=COUNT_ROLES, desk=True):
        return [(t['key'], t['url']) for t in core.tiles(roles, pages, desk)]

    def test_stock_user_gets_scan_receive_and_count(self):
        self.assertEqual(self.keys(['Stock User']), [
            ('scan', '/scan'), ('receive', '/receive'), ('count', '/app/ink-room-count')])

    def test_scan_switches_to_the_desk_ink_scan_page_once_it_exists_and_is_allowed(self):
        pages = dict(COUNT_ROLES, **{'ink-scan': ['Stock User']})
        self.assertEqual(core.tile_url('scan', ['Stock User'], pages, True), '/app/ink-scan')
        self.assertEqual(core.tile_url('scan', ['Ink Room Counter'], pages, True), '/scan')
        self.assertEqual(core.tile_url('scan', ['Stock User'], pages, False), '/scan')

    def test_no_stock_role_sees_only_the_scan_look_up(self):
        self.assertEqual(self.keys(['Employee']), [('scan', '/scan')])

    def test_desk_pages_need_a_system_user_and_an_existing_page(self):
        self.assertNotIn('count', dict(self.keys(['Stock User'], desk=False)))
        self.assertNotIn('count', dict(self.keys(['Stock User'], pages={})))

    def test_counter_without_stock_user_counts_but_cannot_receive(self):
        self.assertEqual(self.keys(['Ink Room Counter']), [('scan', '/scan'), ('count', '/app/ink-room-count')])

    def test_weigh_needs_production_log_and_a_floor_role(self):
        self.assertEqual(core.tile_url('weigh', ['Stock User'], COUNT_ROLES, True, weigh=True), '/weigh')
        self.assertEqual(core.tile_url('weigh', ['VCL Production User'], {}, False, weigh=True), '/weigh')
        self.assertIsNone(core.tile_url('weigh', ['Stock User'], COUNT_ROLES, True, weigh=False))
        self.assertIsNone(core.tile_url('weigh', ['Employee'], COUNT_ROLES, True, weigh=True))
        self.assertEqual([t['key'] for t in core.tiles(['Stock User'], COUNT_ROLES, True, weigh=True)],
                         ['scan', 'receive', 'count', 'weigh'])

    def test_go_only_follows_known_allowed_tiles(self):
        self.assertEqual(core.go_target('count', ['Stock User'], COUNT_ROLES, True), '/app/ink-room-count')
        self.assertIsNone(core.go_target('receive', ['Employee'], COUNT_ROLES, True))
        for bad in (None, '', 'https://evil.example', '//evil.example', 'nope'):
            self.assertIsNone(core.go_target(bad, ['System Manager'], COUNT_ROLES, True), bad)


class Manifest(unittest.TestCase):
    def test_installable_and_scoped_to_the_whole_site(self):
        m = core.manifest()
        self.assertEqual((m['display'], m['scope'], m['id']), ('standalone', '/', '/stock-app'))
        self.assertTrue(m['start_url'].startswith('/stock-app'))
        sizes = {(i['sizes'], i['purpose']) for i in m['icons']}
        self.assertTrue({('192x192', 'any'), ('512x512', 'any'), ('512x512', 'maskable')} <= sizes)
        self.assertEqual([s['url'] for s in m['shortcuts']], ['/stock-app?go=scan', '/stock-app?go=receive', '/stock-app?go=count', '/stock-app?go=weigh'])

    def test_icon_files_exist(self):
        import os
        root = os.path.join(os.path.dirname(stock_app.__file__), 'public')
        icons = [i['src'] for i in core.manifest()['icons']] + ['/assets/vcl_procurement/images/stock/icon-180.png']
        for src in icons:
            self.assertTrue(os.path.isfile(os.path.join(root, src.split('/vcl_procurement/', 1)[1])), src)


class RootFiles(unittest.TestCase):
    def test_serves_manifest_and_worker_and_nothing_else(self):
        r = stock_app.StockAppFiles('/stock.webmanifest').render()
        self.assertEqual(r.mimetype, 'application/manifest+json')
        self.assertEqual(json.loads(r.get_data(as_text=True))['name'], 'VCL Stock')
        w = stock_app.StockAppFiles('stock-sw.js').render()
        self.assertEqual(w.mimetype, 'text/javascript')
        self.assertIn("addEventListener('fetch'", w.get_data(as_text=True))
        self.assertEqual(w.headers['Cache-Control'], 'no-cache')
        for other in ('stock', 'app/ink-room-count', 'stock.webmanifest/x', 'assets/stock-sw.js'):
            self.assertFalse(stock_app.StockAppFiles(other).can_render(), other)


class Access(unittest.TestCase):
    def test_reads_page_roles_for_the_two_desk_pages(self):
        calls = []

        def get_all(doctype, filters=None, fields=None, pluck=None):
            calls.append(doctype)
            if doctype == 'Page':
                return ['ink-room-count']
            return [types.SimpleNamespace(parent='ink-room-count', role='Stock User')]
        frappe.get_all = get_all
        frappe.session = types.SimpleNamespace(user='peter@vimit.com')
        frappe.get_roles = lambda user=None: ['Stock User']
        frappe.db = types.SimpleNamespace(get_value=lambda *a, **k: 'System User')
        frappe.get_installed_apps = lambda: ['frappe', 'erpnext', 'production_log', 'vcl_procurement']
        roles, pages, desk, weigh = stock_app.user_access()
        self.assertEqual((roles, pages, desk, weigh), (['Stock User'], {'ink-room-count': ['Stock User']}, True, True))
        self.assertEqual(core.tiles(roles, pages, desk, weigh)[-1]['url'], '/weigh')


if __name__ == '__main__':
    unittest.main()
