"""Ink scan page: rules (no frappe) and the server wiring that matters. No bench."""
import datetime
import json
import types
import unittest
from unittest.mock import patch

from vcl_procurement.tests.test_reel_intake import frappe, _Thrown
from vcl_procurement import ink_scan_core as core

ROOM = 'Ink Room - VCL'
ITEMS = [dict(name='CYAN-F', item_name='Process Cyan Faha', stock_uom='Kg'),
         dict(name='CYAN-L', item_name='Process Cyan (LPC)', stock_uom='Kg'),
         dict(name='CYAN-B', item_name='Farben - Process Cyan', stock_uom='Kg'),
         dict(name='BLK', item_name='Process Black Faha', stock_uom='Kg'),
         dict(name='GLUE', item_name='Clear Glue', stock_uom='Kg')]


class Access(unittest.TestCase):
    def test_only_issuers_issue_and_move_everyone_on_the_page_marks_empty(self):
        peter = core.access(['Stock User', 'Ink Issuer'])
        op = core.access(['Stock User'])
        radhika = core.access(['Purchase User'])
        self.assertEqual((peter['issue'], peter['move'], peter['empty']), (True, True, True))
        self.assertEqual((op['view'], op['issue'], op['move'], op['empty'], op['reorder']), (True, False, False, True, True))
        self.assertEqual((radhika['buy'], radhika['issue']), (True, False))
        self.assertFalse(core.access(['Accounts User'])['view'])
        self.assertTrue(core.access(['Stock Manager'])['issue'])


class Scans(unittest.TestCase):
    def test_every_label_form_reads_as_the_tin(self):
        for code in ('VCL-IC-2026-00042', 'vcl-ic-2026-00042', 'https://x.frappe.cloud/receive?c=VCL-IC-2026-00042',
                     'https://x/compass/containers/VCL-IC-2026-00042', '/compass/stock-tags/VCL-IC-2026-00042',
                     'https://x/app/ink-scan/VCL-IC-2026-00042'):
            self.assertEqual(core.tin_id(code), 'VCL-IC-2026-00042')
        for code in ('', None, 'VCL-RL-2026-00001', 'JC-4471'):
            self.assertIsNone(core.tin_id(code))


class Colours(unittest.TestCase):
    def test_brand_word_is_taken_out_of_the_name(self):
        self.assertEqual([core.colour_of(i) for i in ITEMS],
                         ['Process Cyan', 'Process Cyan', 'Process Cyan', 'Process Black', 'Clear Glue'])
        self.assertEqual([core.brand_of(i['item_name']) for i in ITEMS], ['Faha', 'LPC', 'Farben', 'Faha', ''])
        # A brand inside another word is not a brand.
        self.assertEqual(core.brand_of('Lpcx Red'), '')

    def test_override_and_template_win(self):
        self.assertEqual(core.colour_of(dict(name='X', item_name='Ink 7'), overrides={'X': 'Reflex Blue'}), 'Reflex Blue')
        self.assertEqual(core.colour_of(dict(name='V', item_name='Cyan F', variant_of='CYAN'), template_names={'CYAN': 'Process Cyan'}),
                         'Process Cyan')

    def test_colour_total_and_stock_per_brand(self):
        cmap = core.colours(ITEMS, bins={'CYAN-F': 5, 'CYAN-L': 5, 'BLK': 0}, tins={'CYAN-F': [2.5, 2.5], 'CYAN-L': [5]},
                            levels={'CYAN-F': (10, 20), 'CYAN-L': (8, 25)})
        c = cmap['process-cyan']
        self.assertEqual((c['qty'], c['tins'], c['level'], c['reorder_qty'], c['state']), (10, 3, 10, 25, 'ok'))
        self.assertEqual([(b['brand'], b['qty'], b['tins'], b['pack']) for b in c['brands']],
                         [('Faha', 5, 2, 2.5), ('Farben', 0, 0, None), ('LPC', 5, 1, 5)])
        self.assertEqual(cmap['process-black']['state'], 'out')
        self.assertEqual(core.stock_state(4, 10), 'low')
        self.assertEqual([c['key'] for c in core.find(cmap, 'cyan')], ['process-cyan'])
        self.assertEqual([c['key'] for c in core.find(cmap, 'lpc')], ['process-cyan'])
        self.assertEqual(core.find(cmap, ''), [])


class Tins(unittest.TestCase):
    def tin(self, **kw):
        t = dict(source='Stock Container', status='Arrival checked', warehouse=ROOM, nominal_qty=2.5)
        t.update(kw)
        return t

    def test_states(self):
        S = lambda t, ev=(): core.tin_state(t, list(ev), ROOM)['state']
        self.assertEqual(S(self.tin()), 'in_room')
        self.assertEqual(S(self.tin(status='Expected')), 'not_arrived')
        self.assertEqual(S(self.tin(status='On hold')), 'on_hold')
        self.assertEqual(S(self.tin(warehouse='Warehouse 2 - VCL')), 'elsewhere')
        self.assertEqual(S(self.tin(), [dict(event='Issued')]), 'issued')
        self.assertEqual(S(self.tin(), [dict(event='Issued'), dict(event='Empty')]), 'empty')
        self.assertEqual(S(dict(source='Physical Stock Unit', status='Available', warehouse=ROOM, count_outcome='Not found')), 'not_found')

    def test_actions_follow_state_and_role(self):
        can = core.access(['Stock User', 'Ink Issuer'])
        op = core.access(['Stock User'])
        in_room = core.tin_state(self.tin(), [], ROOM)
        issued = core.tin_state(self.tin(), [dict(event='Issued')], ROOM)
        self.assertEqual(core.actions(in_room, can), dict(issue=True, move=True, empty=False, reorder=True))
        self.assertEqual(core.actions(in_room, op), dict(issue=False, move=False, empty=False, reorder=True))
        # Re-scan of an issued tin: no second issue, only Mark empty.
        self.assertEqual(core.actions(issued, can), dict(issue=False, move=False, empty=True, reorder=True))
        self.assertTrue(core.actions(issued, op)['empty'])

    def test_tin_quantity(self):
        self.assertEqual(core.tin_qty(dict(nominal_qty=2.5)), 2.5)
        self.assertEqual(core.tin_qty(dict(nominal_qty=2.5, received_qty=2.4)), 2.4)
        self.assertEqual(core.tin_qty(dict(nominal_qty=20, observed_qty=7.5, quantity_known=1)), 7.5)
        self.assertEqual(core.tin_qty(dict(nominal_qty=20, observed_qty=7.5, quantity_known=0)), 20)
        self.assertIsNone(core.tin_qty(dict()))


class Issue(unittest.TestCase):
    def form(self, **kw):
        f = dict(purpose='job_card', job_card=' jc-4471 ', collected_by='Brian Otieno', qty='')
        f.update(kw)
        return f

    def test_job_card_issue_defaults_to_whole_tin(self):
        p = core.issue_plan(self.form(), 2.5)
        self.assertEqual((p['qty'], p['job_card'], p['entry_type']), (2.5, 'JC-4471', 'Material Issue'))
        self.assertIn('JC-4471', p['remarks'])
        self.assertIn('Brian Otieno', p['remarks'])
        self.assertEqual(core.issue_plan(self.form(qty='1.25'), 2.5)['qty'], 1.25)

    def test_refusals(self):
        for bad in (self.form(job_card=''), self.form(collected_by=''), self.form(qty='3'), self.form(qty='0'),
                    self.form(qty='abc'), self.form(job_card='JC<script>'), self.form(purpose='work_order', work_order='WO-1'),
                    self.form(purpose='general'), self.form(purpose='general', reason='Other'), self.form(purpose='x'), None):
            with self.assertRaises(ValueError, msg=str(bad)):
                core.issue_plan(bad, 2.5)
        with self.assertRaises(ValueError):
            core.issue_plan(self.form(), None)  # no known quantity and none typed
        self.assertEqual(core.issue_plan(self.form(qty='1'), None)['qty'], 1)

    def test_general_use_and_work_order(self):
        p = core.issue_plan(self.form(purpose='general', job_card='', reason='Covers'), 2.5)
        self.assertEqual((p['entry_type'], p['reason'], p['job_card']), ('Material Issue', 'Covers', ''))
        p = core.issue_plan(self.form(purpose='general', reason='Other', note='press wash'), 2.5)
        self.assertIn('press wash', p['remarks'])
        p = core.issue_plan(self.form(purpose='work_order', work_order='MFG-WO-2026-00001'), 2.5, work_orders_on=True)
        self.assertEqual(p['entry_type'], 'Material Transfer for Manufacture')

    def test_move(self):
        p = core.move_plan(dict(to='Quarantine - VCL', reason='lid damaged'), 2.5, ROOM, {'Quarantine - VCL', ROOM})
        self.assertEqual((p['to'], p['qty']), ('Quarantine - VCL', 2.5))
        for bad in (dict(to=ROOM, reason='x'), dict(to='Nowhere', reason='x'), dict(to='Quarantine - VCL', reason='')):
            with self.assertRaises(ValueError):
                core.move_plan(bad, 2.5, ROOM, {'Quarantine - VCL', ROOM})


class Reorder(unittest.TestCase):
    BRANDS = {'Faha': 'CYAN-F', 'LPC': 'CYAN-L'}

    def test_any_brand_names_the_default_item_and_says_so(self):
        p = core.reorder_plan(dict(qty='20', note='long run'), self.BRANDS, 'CYAN-F', '2026-12-18')
        self.assertEqual((p['item_code'], p['brand'], p['qty']), ('CYAN-F', 'Any brand', 20))
        self.assertEqual(p['description'], 'ANY BRAND OK - long run')
        p = core.reorder_plan(dict(qty='10', brand='LPC', needed_by='2026-12-20'), self.BRANDS, 'CYAN-F', '2026-12-18')
        self.assertEqual((p['item_code'], p['description'], p['needed_by']), ('CYAN-L', 'LPC ONLY', '2026-12-20'))

    def test_refusals(self):
        for bad in (dict(qty=''), dict(qty='-1'), dict(qty='5', brand='Farben'), dict(qty='5', needed_by='2026-12-01'),
                    dict(qty='5', needed_by='soon')):
            with self.assertRaises(ValueError):
                core.reorder_plan(bad, self.BRANDS, 'CYAN-F', '2026-12-18')

    def test_open_orders_warn_only_for_what_is_left(self):
        out = core.open_orders(
            [dict(parent='MR-1', item_code='CYAN-F', qty=20, ordered_qty=20, docstatus=1, transaction_date='2026-12-10'),
             dict(parent='MR-2', item_code='CYAN-F', qty=20, ordered_qty=5, docstatus=1, transaction_date='2026-12-12'),
             dict(parent='MR-3', item_code='CYAN-L', qty=10, ordered_qty=0, docstatus=0, transaction_date='2026-12-13')],
            [dict(parent='PO-1', item_code='CYAN-F', qty=10, received_qty=10, transaction_date='2026-12-01'),
             dict(parent='PO-2', item_code='CYAN-L', qty=10, received_qty=2.5, supplier='LPC Ltd', transaction_date='2026-12-11')])
        self.assertEqual([(o['name'], o['qty'], o['draft']) for o in out],
                         [('MR-3', 10, True), ('MR-2', 15, False), ('PO-2', 7.5, False)])


class Life(unittest.TestCase):
    def test_tin_life(self):
        self.assertEqual(core.life_days('2026-12-08 09:00', datetime.datetime(2026, 12, 14, 8)), 6)
        self.assertIsNone(core.life_days('2026-12-14', '2026-12-08'))
        s = core.life_summary([dict(brand='Faha', issued_at='2026-12-01', emptied_at='2026-12-07'),
                               dict(brand='Faha', issued_at='2026-12-01', emptied_at='2026-12-05'),
                               dict(brand='LPC', issued_at='2026-11-01', emptied_at='2026-11-14')])
        self.assertEqual((s['tins'], s['days']), (3, 7.7))
        self.assertEqual(s['brands'], [dict(brand='Faha', tins=2, days=5.0), dict(brand='LPC', tins=1, days=13.0)])
        self.assertIsNone(core.life_summary([]))


class PoStep(unittest.TestCase):
    def test_options(self):
        brands = [dict(brand='Faha', item_code='F', item_name='Cyan Faha', qty=5),
                  dict(brand='Farben', item_code='B', item_name='Cyan Farben', qty=0),
                  dict(brand='LPC', item_code='L', item_name='Cyan LPC', qty=5)]
        buys = {'F': dict(supplier='Faha Ltd', rate=1950, date=datetime.date(2026, 11, 28)),
                'B': dict(supplier='Farben', rate=1780, date=datetime.date(2026, 10, 15))}
        opts = {o['brand']: o for o in core.supplier_options(brands, buys, {'F': 3, 'L': 2}, 'Faha')}
        self.assertTrue(opts['Faha']['last_bought'] and not opts['Faha']['cheapest'] and not opts['Faha']['off_brand'])
        self.assertTrue(opts['Farben']['cheapest'] and opts['Farben']['off_brand'])
        self.assertEqual((opts['LPC']['supplier'], opts['LPC']['lead_days'], opts['LPC']['rate']), (None, 2, None))
        self.assertFalse(any(o['off_brand'] for o in core.supplier_options(brands, buys, {})))


# ---------------------------------------------------------------- server wiring

class _Doc(dict):
    __getattr__ = dict.get

    def __setattr__(self, k, v):
        self[k] = v

    def append(self, key, row):
        self.setdefault(key, []).append(_Doc(row))

    def insert(self, **kw):
        self['name'] = self.get('name') or 'SE-0001'
        self['docstatus'] = 0
        return self

    def submit(self):
        self['docstatus'] = 1


class Wiring(unittest.TestCase):
    def setUp(self):
        from vcl_procurement import ink_scan as api
        self.api = api
        self.events = []
        self.created = []
        tin = dict(name='VCL-IC-2026-00042', item_code='CYAN-F', item_name='Process Cyan Faha', stock_uom='Kg',
                   nominal_qty=2.5, received_qty=None, status='Arrival checked', warehouse=ROOM, company='VCL', batch=None)
        self.tin = tin
        events = self.events

        def exists(dt, name=None):
            if dt == 'DocType':
                return True
            if dt == 'Stock Container':
                return name == tin['name']
            return False

        def get_value(dt, name, fields=None, as_dict=False, for_update=False):
            if dt == 'Stock Container':
                return _Doc(tin) if as_dict else tin['name']
            if dt == 'Ink Tin Event':
                return next((e['name'] for e in events if e['request_id'] == name['request_id']), None)
            if dt == 'Account':
                return '5111.2 - Ink - VCL'
            if dt == 'Item':
                return 0
            if dt == 'Warehouse':
                return 'VCL'
            return None

        def get_all(dt, filters=None, fields=None, pluck=None, **kw):
            if dt == 'Ink Tin Event':
                rows = [e for e in events if not filters or not filters.get('tin_id') or e['tin_id'] in filters['tin_id'][1]]
                return [e['tin_id'] for e in rows] if pluck else [_Doc(e) for e in rows]
            return []

        class _Event(_Doc):
            def insert(self, **kw):
                self['name'] = 'EV-%d' % (len(events) + 1)
                events.append(dict(self, event_at=str(self['event_at'])))
                return self

        def get_doc(d):
            return _Event(d)

        def new_doc(dt):
            d = _Doc(doctype=dt)
            self.created.append(d)
            return d

        db = types.SimpleNamespace(exists=exists, get_value=get_value, set_value=lambda *a: None)
        self.patches = [patch.object(frappe, 'db', db, create=True), patch.object(frappe, 'get_all', get_all, create=True),
                        patch.object(frappe, 'get_doc', get_doc, create=True), patch.object(frappe, 'new_doc', new_doc, create=True),
                        patch.object(frappe, 'get_roles', lambda: ['Stock User', 'Ink Issuer'], create=True),
                        patch.object(frappe, 'conf', {}, create=True),
                        patch.object(frappe, 'session', types.SimpleNamespace(user='peter@vimit.com'), create=True),
                        patch.object(api, '_room', lambda: ROOM),
                        patch.object(api, '_colour_of_item', lambda code: None),
                        patch.object(api, 'now_datetime', lambda: datetime.datetime(2026, 12, 18, 10, 0))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def test_issue_posts_one_draft_material_issue_and_warns_on_rescan(self):
        form = json.dumps(dict(purpose='job_card', job_card='JC-4471', collected_by='Brian'))
        out = self.api.issue('r1', 'https://x/receive?c=VCL-IC-2026-00042', form)
        se = self.created[0]
        self.assertEqual((se.stock_entry_type, se.company, len(se['items'])), ('Material Issue', 'VCL', 1))
        row = se['items'][0]
        self.assertEqual((row.item_code, row.qty, row.s_warehouse, row.expense_account), ('CYAN-F', 2.5, ROOM, '5111.2 - Ink - VCL'))
        self.assertEqual(se.docstatus, 0)  # draft until ink_scan_post is 1
        self.assertFalse(out['stock_entry']['submitted'])
        self.assertEqual(out['state']['state'], 'issued')
        self.assertEqual((self.events[0]['event'], self.events[0]['job_card'], self.events[0]['stock_entry']),
                         ('Issued', 'JC-4471', 'SE-0001'))
        # The same press again returns, it does not issue twice.
        self.api.issue('r1', 'VCL-IC-2026-00042', form)
        self.assertEqual(len(self.created), 1)
        # A new press on an issued tin is refused.
        with self.assertRaises(_Thrown):
            self.api.issue('r2', 'VCL-IC-2026-00042', form)

    def test_posting_switch_submits(self):
        with patch.object(frappe, 'conf', {'ink_scan_post': 1}, create=True):
            out = self.api.issue('r1', 'VCL-IC-2026-00042', dict(purpose='general', reason='Covers', collected_by='Brian'))
        self.assertEqual(self.created[0].docstatus, 1)
        self.assertTrue(out['stock_entry']['submitted'])

    def test_operators_cannot_issue_but_can_mark_empty(self):
        with patch.object(frappe, 'get_roles', lambda: ['Stock User'], create=True):
            with self.assertRaises(_Thrown):
                self.api.issue('r1', 'VCL-IC-2026-00042', dict(purpose='job_card', job_card='JC-1', collected_by='B'))
        self.api.issue('r1', 'VCL-IC-2026-00042', dict(purpose='job_card', job_card='JC-1', collected_by='B'))
        with patch.object(frappe, 'get_roles', lambda: ['Stock User'], create=True), \
                patch.object(self.api, 'now_datetime', lambda: datetime.datetime(2026, 12, 24, 10, 0)):
            out = self.api.mark_empty('r2', 'VCL-IC-2026-00042')
        self.assertEqual(len(self.created), 1)  # Mark empty moves no stock
        self.assertEqual((self.events[-1]['event'], self.events[-1]['life_days']), ('Empty', 6))
        self.assertIn('6 days', out['message'])

    def test_mark_empty_needs_an_issued_tin(self):
        with self.assertRaises(_Thrown):
            self.api.mark_empty('r1', 'VCL-IC-2026-00042')


class ReceiveRedirect(unittest.TestCase):
    def test_arrived_tins_open_the_scan_page(self):
        import importlib
        rp = importlib.import_module('vcl_procurement.www.receive')
        status = {'VCL-IC-2026-00001': 'Expected', 'VCL-IC-2026-00002': 'Arrival checked'}
        db = types.SimpleNamespace(
            exists=lambda dt, name=None: (name in status) if dt == 'Stock Container' else (dt == 'Page' or name == 'VCL-IC-2026-00009'),
            get_value=lambda dt, name, f: status[name])
        with patch.object(frappe, 'db', db, create=True):
            self.assertIsNone(rp.scan_target('VCL-IC-2026-00001'))
            self.assertEqual(rp.scan_target('VCL-IC-2026-00002'), '/app/ink-scan/VCL-IC-2026-00002')
            self.assertEqual(rp.scan_target('VCL-IC-2026-00009'), '/app/ink-scan/VCL-IC-2026-00009')
            self.assertIsNone(rp.scan_target('VCL-IC-2026-00404'))
            self.assertIsNone(rp.scan_target(None))


if __name__ == '__main__':
    unittest.main()
