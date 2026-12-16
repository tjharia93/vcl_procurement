"""Ink Room count Desk page: Register, Tick, Book on the existing functions. No bench."""
import json
import types
import unittest
from unittest.mock import patch

from vcl_procurement.tests.test_reel_intake import frappe, Doc, _Thrown
from vcl_procurement.tests import test_existing_stock as tes
from vcl_procurement import ink_count as api, ink_count_core as core, existing_stock_core as sheet_rules, tagged_stock

BATCH = '097324a3-6950-4002-8d4c-271955b15262'
ROOM = 'Ink Room - VCL'
TANUJ = 'tanuj.haria@vimit.com'


def form(**kw):
    f = dict(batch=BATCH, item_code='CYAN-FAHA', item_name='Process Cyan Faha', stock_uom='Kg', nominal_qty=20,
             full_count=3, opened=['7.5', ''], observed_on='2026-11-16')
    f.update(kw)
    return f


class Rules(unittest.TestCase):
    def test_access_counters_count_and_only_tanuj_books(self):
        A = lambda roles, user='peter@test': core.access(roles, user, {TANUJ})
        self.assertEqual(A(['Ink Room Counter']), dict(count=True, book=False))
        self.assertEqual(A(['Stock User']), dict(count=True, book=False))
        self.assertEqual(A(['Stock User'], TANUJ), dict(count=True, book=False))
        self.assertEqual(A(['Purchase User']), dict(count=False, book=False))
        self.assertEqual(A(['Stock Manager']), dict(count=True, book=False))
        self.assertEqual(A(['Stock Manager'], TANUJ), dict(count=True, book=True))
        # The approver list alone is not enough: Book keeps the Stock Manager gate too.
        self.assertEqual(A(['Ink Room Counter'], TANUJ), dict(count=True, book=False))

    def test_one_press_is_one_sheet_full_tins_together_opened_tins_alone(self):
        plans = core.group_plans(form(), 'VCL', ROOM, '2026-11-16')
        self.assertEqual([(p['count'], p['fill_state'], p.get('observed_qty')) for _, p in plans],
                         [(3, 'Full', None), (1, 'Part used', 7.5), (1, 'Unknown', '')])
        self.assertEqual({sheet_rules.sheet_key(ref) for ref, _ in plans}, {'EXIST-BULK-' + BATCH})
        self.assertEqual(len({ref for ref, _ in plans}), 3)
        # The same press rebuilds the same references, so a retry cannot double-register.
        self.assertEqual(plans, core.group_plans(form(), 'VCL', ROOM, '2026-11-16'))
        p = plans[0][1]
        self.assertEqual((p['kind'], p['warehouse'], p['ledger_status'], p['existing_ids']), ('Container', ROOM, 'Not sure', []))

    def test_bad_presses_are_refused(self):
        for bad in (form(batch='nope'), form(full_count=0, opened=[]), form(opened=['20']), form(opened=['-1']),
                    form(full_count=1.5), form(nominal_qty=0), form(observed_on='2026-11-17'), form(full_count=200, opened=['1'])):
            with self.assertRaises(ValueError): core.group_plans(bad, 'VCL', ROOM, '2026-11-16')
        self.assertEqual(len(core.group_plans(form(full_count='', opened=['1']), 'VCL', ROOM, '2026-11-16')), 1)

    def test_scope(self):
        self.assertTrue(core.in_scope('Container', ROOM, ROOM))
        self.assertFalse(core.in_scope('Reel', ROOM, ROOM))
        self.assertFalse(core.in_scope('Container', 'Warehouse 5 - VCL', ROOM))

    def unit(self, name, **kw):
        u = dict(name=name, item_code='CYAN', kind='Container', stock_uom='Kg', fill_state='Full', quantity_known=1,
                 observed_qty=20, count_outcome='Present', status='Available', modified='1')
        u.update(kw)
        return u

    def test_book_routes(self):
        items = {'CYAN': dict(stock_uom='Kg', has_batch_no=0, item_name='Process Cyan'),
                 'MAG': dict(stock_uom='Kg', has_batch_no=1, item_name='Magenta')}
        units = [self.unit('A'), self.unit('B', fill_state='Part used', observed_qty=7.5),
                 self.unit('C', count_outcome='Held', status='On hold'), self.unit('D', count_outcome='Not found')]
        R = lambda us, bal=None: {r['item_code']: r for r in core.book_rows(us, items, bal or {})}
        r = R(units)['CYAN']
        self.assertEqual((r['route'], r['present'], r['counted_qty'], r['held'], r['held_qty'], r['not_found']),
                         ('Opening', 2, 27.5, 1, 20, 1))
        self.assertEqual([u['name'] for u in r['units']], ['A', 'B'])
        self.assertEqual(R(units, {'CYAN': dict(qty=40, valuation_rate=350)})['CYAN']['route'], 'Reconcile')
        self.assertEqual(R(units + [self.unit('E', count_outcome='')])['CYAN']['route'], 'Tick first')
        self.assertEqual(R([self.unit('A', stock_draft='SR-1', stock_draft_status='Draft')])['CYAN']['route'], 'In draft')
        done = R([self.unit('A', stock_draft='SR-1', stock_draft_status='Submitted')])['CYAN']
        self.assertEqual((done['route'], done['drafts']), ('Done', ['SR-1']))
        unknown = R([self.unit('A', fill_state='Unknown', quantity_known=0, observed_qty=None)])['CYAN']
        self.assertTrue(unknown['blockers'])
        mag = R([self.unit('M', item_code='MAG')], {'MAG': dict(qty=5)})['MAG']
        self.assertEqual(mag['route'], 'Reconcile'); self.assertTrue(mag['blockers'])

    def test_book_stock_splits_into_tins_and_no_tin(self):
        items = {'CYAN': dict(stock_uom='Kg', has_batch_no=0, item_name='Process Cyan'),
                 'BLACK': dict(stock_uom='Kg', has_batch_no=0, item_name='Black')}
        units = [self.unit('A'), self.unit('B', fill_state='Part used', observed_qty=7.5),
                 self.unit('C', count_outcome='Held', status='On hold')]
        rows = {r['item_code']: r for r in core.book_rows(
            units, items, {'CYAN': dict(qty=100, valuation_rate=350), 'BLACK': dict(qty=60)},
            {'CYAN': dict(tins=2, qty=40)})}
        c = rows['CYAN']
        # 100 in the books: 40 in purchase tins, 47.5 in counted tins (20 of it held), 12.5 in no tin.
        self.assertEqual((c['book_qty'], c['po_qty'], c['in_tins_qty'], c['not_in_tins_qty'], c['target_qty'], c['route']),
                         (100, 40, 87.5, 12.5, 67.5, 'Reconcile'))
        b = rows['BLACK']
        self.assertEqual((b['route'], b['in_tins_qty'], b['not_in_tins_qty']), ('Not counted', 0, 60))
        same = core.book_rows([self.unit('A')], items, {'CYAN': dict(qty=60)}, {'CYAN': dict(tins=2, qty=40)})[0]
        self.assertEqual((same['route'], same['not_in_tins_qty']), ('Matches', 0))
        over = core.book_rows([self.unit('A')], items, {'CYAN': dict(qty=5)})[0]
        self.assertEqual(over['not_in_tins_qty'], -15)

    def test_tin_totals_for_the_register_tab(self):
        units = [self.unit('A', count_outcome=''), self.unit('B', fill_state='Unknown', quantity_known=0, observed_qty=None),
                 self.unit('C', count_outcome='Not found')]
        t = core.tin_totals(units, {'CYAN': dict(tins=1, qty=20)})['CYAN']
        self.assertEqual(t, dict(tins=3, qty=40, unknown=1))
        self.assertEqual(core.split(55, 40), dict(book_qty=55, in_tins_qty=40, not_in_tins_qty=15))

    def test_reconciliation_lines_only_for_clean_reconcile_rows(self):
        row = dict(item_code='CYAN', route='Reconcile', blockers=[], target_qty=27.5, valuation_rate=350)
        self.assertEqual(core.reconciliation_lines([row], ROOM),
                         [dict(item_code='CYAN', warehouse=ROOM, qty=27.5, valuation_rate=350)])
        for bad in ([dict(row, route='Opening')], [dict(row, blockers=['x'])], []):
            with self.assertRaises(ValueError): core.reconciliation_lines(bad, ROOM)


class Page(unittest.TestCase):
    """Wiring on the existing-stock test harness (fake frappe, in-memory records)."""

    def setUp(self):
        tes.Workflow.setUp(self)
        self.docs[('Warehouse', ROOM)] = self.Saved(name=ROOM, company='VCL')
        self.docs[('Item', 'CYAN-FAHA')] = self.Saved(doctype='Item', name='CYAN-FAHA', item_name='Process Cyan Faha',
                                                       disabled=0, is_stock_item=1, stock_uom='Kg', has_batch_no=0)
        self.roles = ['Ink Room Counter']
        self.bins = []
        base_get_all = frappe.get_all.side_effect

        def get_list(dt, **kw):
            if dt == 'Bin':
                return [types.SimpleNamespace(**b) for b in self.bins]
            if dt == 'Item' and 'filters' in kw and 'name' in kw['filters']:
                want = kw['filters']['name'][1]
                return [Doc({k: d.get(k) for k in kw['fields']}) for (t, n), d in self.docs.items() if t == 'Item' and n in want]
            kw.pop('order_by', None); kw.pop('limit_page_length', None)
            return base_get_all(dt, **kw)
        for p in [patch.object(frappe, 'get_list', side_effect=get_list),
                  patch.object(frappe, 'get_roles', side_effect=lambda: list(self.roles)),
                  patch.object(api, 'nowdate', return_value='2026-11-16'),
                  patch.object(tagged_stock, 'container_items', return_value=[types.SimpleNamespace(name='CYAN-FAHA', item_name='Process Cyan Faha', stock_uom='Kg')]),
                  patch('vcl_procurement.container_tracking._item', side_effect=lambda code: self.docs[('Item', code)]),
                  patch.object(tagged_stock, 'nowdate', return_value='2026-11-16')]:
            p.start(); self.addCleanup(p.stop)
        self.as_user('peter@test')

    unit = tes.Workflow.unit
    as_user = tes.Workflow.as_user

    def press(self, **kw):
        return api.register_group(json.dumps(form(**kw)), physically_verified=1)

    def tick(self, sheet, outcomes, sheet_id='T1'):
        rows = [dict(name=n, modified=self.unit(n).modified, outcome=o, note='' if o == 'Present' else 'Why')
                for n, o in outcomes.items()]
        return api.tick(sheet_id, sheet, 'Peter', '2026-11-16', json.dumps(rows))

    def test_counter_registers_one_sheet_in_the_ink_room_and_a_retry_reuses_it(self):
        out = self.press()
        self.assertEqual(out['sheet'], 'EXIST-BULK-' + BATCH)
        self.assertEqual(len(out['units']), 5)
        self.assertFalse(out['reused']); self.assertFalse(out['stock_posted'])
        u = self.unit(out['units'][3]['name'])
        self.assertEqual((u.kind, u.warehouse, u.item_code, u.fill_state, u.observed_qty), ('Container', ROOM, 'CYAN-FAHA', 'Part used', 7.5))
        self.assertTrue(all(n.startswith('VCL-IC-2026-') for n in (x['name'] for x in out['units'])))
        again = self.press()
        self.assertTrue(again['reused'])
        self.assertEqual([x['name'] for x in again['units']], [x['name'] for x in out['units']])
        page = api.count_page()
        sheet = next(s for s in page['sheets'] if s['reference'] == out['sheet'])
        self.assertEqual((len(sheet['units']), sheet['summary']['unchecked']), (5, 5))
        self.assertEqual(page['access'], dict(count=True, book=False))
        self.assertEqual(page['warehouse'], ROOM)

    def purchase_tin(self, name='VCL-IC-2026-00900', receipt='MAT-PRE-1', submitted=1):
        self.docs[('Stock Container', name)] = self.Saved(name=name, item_code='CYAN-FAHA', nominal_qty=20, received_qty=None,
                                                          warehouse=ROOM, status='Arrival checked', purchase_receipt=receipt)
        self.docs[('Purchase Receipt', receipt)] = self.Saved(name=receipt, docstatus=submitted)

    def test_count_page_shows_book_stock_in_tins_and_in_no_tin(self):
        self.press(full_count=2, opened=['7.5'])
        self.purchase_tin()
        self.purchase_tin('VCL-IC-2026-00901', 'MAT-PRE-2', submitted=0)  # receipt still a draft: not in the books
        self.bins = [dict(item_code='CYAN-FAHA', actual_qty=100.0, valuation_rate=310.0)]
        ink = next(i for i in api.count_page()['items'] if i['name'] == 'CYAN-FAHA')
        self.assertEqual((ink['book_qty'], ink['tins'], ink['in_tins_qty'], ink['not_in_tins_qty']), (100, 4, 67.5, 32.5))

    def test_unknown_opened_tin_stays_unknown(self):
        out = self.press()
        self.assertIsNone(out['units'][4]['observed_qty'])
        self.assertIn('quantity unknown', out['units'][4]['spec'])

    def test_without_a_count_role_nothing_works(self):
        self.roles = ['Purchase User']
        for call in (api.count_page, self.press):
            with self.assertRaises(_Thrown): call()

    def test_counter_ticks_ink_room_sheets_only(self):
        out = self.press()
        names = [u['name'] for u in out['units']]
        res = self.tick(out['sheet'], {names[0]: 'Present', names[1]: 'Held', names[2]: 'Not found'})
        self.assertFalse(res['reused'])
        self.assertEqual((self.unit(names[0]).count_outcome, self.unit(names[1]).status), ('Present', 'On hold'))
        # REG-1 is a reel registration from the harness, not an Ink Room tin.
        with self.assertRaises(_Thrown): self.tick('REG-1', {'VCL-RL-2026-00001': 'Present'}, 'T2')
        with self.assertRaises(_Thrown): api.labels('REG-1')

    def test_labels_for_the_sheet(self):
        out = self.press(full_count=2, opened=[])
        with patch('vcl_procurement.reel_intake._qr', return_value='data:,QR') as qr:
            html = api.labels(out['sheet'])['html']
        for u in out['units']:
            self.assertIn(u['name'], html)
        self.assertIn('NOMINAL PACK: 20 Kg', html)
        self.assertTrue(all('/compass/stock-tags/VCL-IC-' in c.args[0] for c in qr.call_args_list))

    def test_book_is_refused_to_counters_and_other_managers(self):
        for roles, user in ((['Ink Room Counter'], TANUJ), (['Stock Manager'], 'store@test')):
            self.roles = roles; self.as_user(user)
            for call in (api.book_page, lambda: api.reconcile_lines('["CYAN-FAHA"]'),
                         lambda: api.book_opening('R1', 'CYAN-FAHA', 300, '2026-11-16')):
                with self.assertRaises(_Thrown): call()

    def counted(self):
        out = self.press(opened=['7.5'])
        names = [u['name'] for u in out['units']]
        self.tick(out['sheet'], {n: 'Present' for n in names})
        self.roles = ['Stock Manager']; self.as_user(TANUJ)
        return names

    def test_tanuj_books_an_ink_the_books_do_not_hold_as_an_opening_draft(self):
        names = self.counted()
        row = next(r for r in api.book_page()['rows'] if r['item_code'] == 'CYAN-FAHA')
        self.assertEqual((row['route'], row['counted_qty'], row['present']), ('Opening', 67.5, 4))
        with self.assertRaises(_Thrown): api.reconcile_lines('["CYAN-FAHA"]')
        out = api.book_opening('OPEN-1', 'CYAN-FAHA', 300, '2026-11-16')
        sr = self.inserted[-1]
        self.assertEqual((sr.purpose, [(r['item_code'], r['warehouse'], r['qty'], r['valuation_rate']) for r in sr.items]),
                         ('Opening Stock', [('CYAN-FAHA', ROOM, 67.5, 300)]))
        self.assertEqual({self.unit(n).ledger_status for n in names}, {'Opening review needed'})
        self.assertEqual({self.unit(n).stock_draft_status for n in names}, {'Draft'})
        self.assertTrue(api.book_opening('OPEN-1', 'CYAN-FAHA', 300, '2026-11-16')['reused'])
        self.assertEqual(len(self.inserted), 1)

    def test_tanuj_reconciles_an_ink_the_books_already_hold(self):
        names = self.counted()
        self.bins = [dict(item_code='CYAN-FAHA', actual_qty=55.0, valuation_rate=310.0)]
        with self.assertRaises(_Thrown): api.book_opening('OPEN-1', 'CYAN-FAHA', 300, '2026-11-16')
        self.purchase_tin()
        out = api.reconcile_lines('["CYAN-FAHA"]')
        # The balance becomes what the tins hold: 67.5 counted plus a 20 kg purchase tin.
        self.assertEqual(out['lines'], [dict(item_code='CYAN-FAHA', warehouse=ROOM, qty=87.5, valuation_rate=310.0)])
        self.assertEqual({self.unit(n).ledger_status for n in names}, {'Already recorded'})
        self.assertEqual(self.inserted, [])  # no voucher saved; Tanuj saves it in Desk
        self.assertFalse(out['stock_posted'])


class Files(unittest.TestCase):
    def test_page_role_and_permissions_agree(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        page = json.loads((root / 'reel_tracking/page/ink_room_count/ink_room_count.json').read_text())
        self.assertEqual((page['name'], page['module'], page['standard']), ('ink-room-count', 'Reel Tracking', 'Yes'))
        self.assertIn(core.COUNTER, [r['role'] for r in page['roles']])
        for dt in ('physical_stock_unit', 'stock_tag_registration', 'tagging_sheet_return', 'stock_container'):
            perms = json.loads((root / f'reel_tracking/doctype/{dt}/{dt}.json').read_text())['permissions']
            mine = [p for p in perms if p['role'] == core.COUNTER]
            self.assertEqual(len(mine), 1)
            self.assertFalse(any(mine[0].get(k) for k in ('write', 'create', 'delete', 'submit')))
        patches = (root / 'patches.txt').read_text()
        self.assertLess(patches.index('add_ink_room_counter_role'), patches.index('[post_model_sync]'))


if __name__ == '__main__':
    unittest.main()
