"""Any-word item and label search. No bench."""
import json
import sys
import types
import unittest
from unittest.mock import patch

from vcl_procurement.tests.test_reel_intake import frappe, Row, _Thrown
sys.modules.setdefault('frappe.desk', types.ModuleType('frappe.desk'))
_search = sys.modules.setdefault('frappe.desk.search', types.ModuleType('frappe.desk.search'))
if not hasattr(_search, 'search_link'):
    _search.search_link = lambda *a, **k: []
if not hasattr(frappe.utils, 'cint'):
    frappe.utils.cint = lambda x: int(float(x or 0))
if not hasattr(frappe.utils, 'sbool'):
    frappe.utils.sbool = lambda x: {'1': True, 'true': True, '0': False, 'false': False}.get(str(x).lower(), x)
if not hasattr(frappe, 'PermissionError'):
    frappe.PermissionError = type('PermissionError', (Exception,), {})
from vcl_procurement import item_search as api, item_search_core as core
from vcl_procurement.patches import disable_any_word_client_scripts as patcher

DUPLEX = {'value': 'DUPLEX-REEL-1000-300', 'label': 'DUPLEX-REEL-1000-300', 'description': ''}


def label(code, qty=0, is_item=0):
    return {'code': code, 'qty': qty, 'is_item': is_item}


class Rules(unittest.TestCase):
    def test_words_split_on_dashes_and_wildcards(self):
        self.assertEqual(core.words_of(' 300  duplex-1000%x_y '), ['300', 'duplex', '1000', 'x', 'y'])
        self.assertEqual(core.words_of(None), [])
        self.assertEqual(len(core.words_of('a b c d e f g h')), core.MAX_WORDS)

    def test_typed_text_is_only_ever_a_value(self):
        sql, values = core.match_sql('name', ["x'", 'y'])
        self.assertNotIn("x'", sql)
        self.assertEqual((sql.count('%s'), values), (2, ["%x'%", '%y%']))

    def test_label_number_first_then_stock_then_items(self):
        rows, more = core.rank_labels([[label('VCL-RL-2026-00377', 487), label('VCL-RL-2026-03196')], [label('VCL-RL-2026-03196', 5)],
                                       [label('PAPER-3196', 0, 1)]], ['3196'])
        self.assertEqual([r['code'] for r in rows], ['VCL-RL-2026-03196', 'PAPER-3196', 'VCL-RL-2026-00377'])
        self.assertEqual(more, 0)
        rows, more = core.rank_labels([[label('B'), label('A'), label('C', 1)], [label('I', 9, 1)]], ['paper'], 3)
        self.assertEqual(([r['code'] for r in rows], more), (['C', 'A', 'B'], 1))

    def test_merge_keeps_erpnext_rows_first_and_drops_the_rest(self):
        v = lambda *x: [{'value': i} for i in x]
        self.assertEqual(core.merge(v('A'), v('A', 'B', 'Z', 'C'), ['A', 'B', 'C'], 2), v('A', 'B'))

    def test_only_our_scripts_are_switched_off(self):
        self.assertTrue(core.is_any_word_script('BOM Any-word Item Search', "method: 'vcl_item_search'"))
        self.assertTrue(core.is_any_word_script('Stores Issue Any-word Search', "method: 'vcl_stores_search'"))
        self.assertFalse(core.is_any_word_script('BOM Any-word Item Search', 'something else'))
        self.assertFalse(core.is_any_word_script('Reel Count Form', 'vcl_item_search'))


class ItemLink(unittest.TestCase):
    def run_link(self, codes, answer, **kw):
        asked = []

        def search_link(doctype, txt, **k):
            asked.append((txt, k['filters']))
            return answer(txt, k['filters'])
        db = types.SimpleNamespace(sql=lambda q, v: [(c,) for c in codes])
        with patch.object(api, 'search_link', search_link), patch.object(frappe, 'db', db, create=True):
            return api.item_link('Item', '300 duplex 1000', **kw), asked

    def test_matches_go_back_through_the_forms_own_filters(self):
        out, asked = self.run_link(['DUPLEX-REEL-1000-300'], lambda t, f: [DUPLEX] if 'name' in f else [],
                                   query=core.ERPNEXT_QUERY, filters=json.dumps({'is_stock_item': 1}))
        self.assertEqual(out, [DUPLEX])
        self.assertEqual(asked[1], ('', {'is_stock_item': 1, 'name': ['in', ['DUPLEX-REEL-1000-300']]}))

    def test_an_item_the_form_refuses_is_not_shown(self):
        self.assertEqual(self.run_link(['DUPLEX-REEL-1000-300'], lambda t, f: [], filters={'has_batch_no': 0})[0], [])

    def test_list_filters_and_a_filter_on_the_code(self):
        _, asked = self.run_link(['A'], lambda t, f: [], filters='[["Item","is_sales_item","=",1]]')
        self.assertEqual(asked[1][1], [['Item', 'is_sales_item', '=', 1], ['Item', 'name', 'in', ['A']]])
        _, asked = self.run_link(['A'], lambda t, f: [], filters={'name': 'B'})
        self.assertEqual(len(asked), 1)

    def test_bom_is_asked_item_by_item(self):
        out, asked = self.run_link(['DUPLEX-REEL-1000-300'], lambda t, f: [DUPLEX] if t == DUPLEX['value'] else [], query=core.BOM_QUERY)
        self.assertEqual(out, [DUPLEX])
        self.assertEqual([a[0] for a in asked], ['300 duplex 1000', 'DUPLEX-REEL-1000-300'])

    def test_other_searches_are_refused(self):
        for kw in (dict(query='frappe.client.delete'), dict(doctype='User')):
            with self.assertRaises(_Thrown):
                api.item_link(**kw)


class StoresLabels(unittest.TestCase):
    def test_role_is_needed(self):
        with patch.object(frappe, 'get_roles', lambda *a: ['Stock User'], create=True), self.assertRaises(_Thrown):
            api.stores_labels('3195')

    def test_part_label_finds_the_reel_and_its_store(self):
        queries = []

        def sql(q, values, as_dict=False):
            queries.append(q)
            # MariaDB gets one value per placeholder, whatever the source.
            self.assertEqual(q.count('%s'), len(values))
            if not as_dict:
                return [('Soykimau - Raw Material - VCL', 860)]
            return [Row(code='VCL-RL-2026-03195', item_code='D', item_name='Duplex', qty=860, uom='Kg', warehouse='', note='')] if '`tabBatch`' in q else []
        db = types.SimpleNamespace(sql=sql, exists=lambda dt, n: None)
        with patch.object(frappe, 'get_roles', lambda *a: ['VCL CRM Sponsor'], create=True), patch.object(frappe, 'db', db, create=True):
            out = api.stores_labels('3195', 1)
        self.assertEqual((out['exact'], len(out['rows']), out['rows'][0]['warehouse']), (0, 1, 'Soykimau - Raw Material - VCL'))
        self.assertTrue(any('has_batch_no = 0' in q for q in queries))


class Patch(unittest.TestCase):
    def test_disables_ours_only(self):
        saved = []

        class Doc:
            def __init__(self, name): self.name, self.enabled = name, 1
            def save(self, **kw): saved.append((self.name, self.enabled))
        rows = [Row(name='BOM Any-word Item Search', script='vcl_item_search'), Row(name='X Any-word Item Search', script='other')]
        with patch.object(frappe, 'get_all', lambda *a, **k: rows, create=True), patch.object(frappe, 'get_doc', lambda dt, n: Doc(n), create=True):
            patcher.execute()
        self.assertEqual(saved, [('BOM Any-word Item Search', 0)])


if __name__ == '__main__':
    unittest.main()
