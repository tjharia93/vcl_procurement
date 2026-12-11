import unittest
from vcl_procurement import container_receive_core as core
from vcl_procurement import scan_core


class ReceiveRules(unittest.TestCase):
    def test_reads_the_id_from_every_label_kind(self):
        for code in ['VCL-IC-2026-00042', ' vcl-ic-2026-00042 ', 'https://x.frappe.cloud/receive?c=VCL-IC-2026-00042',
                     '/compass/containers/VCL-IC-2026-00042']:
            self.assertEqual(core.container_id(code), 'VCL-IC-2026-00042')
        for code in [None, '', 'PUR-ORD-2026-00328', 'VCL-RL-2026-00001']:
            self.assertIsNone(core.container_id(code))

    def test_scan_screen_reads_new_receive_links(self):
        self.assertEqual(scan_core.normalize('https://x/receive?c=VCL-IC-2026-00042'), ('VCL-IC-2026-00042', 'IC'))
        self.assertEqual(scan_core.normalize('/compass/containers/VCL-IC-2026-00042'), ('VCL-IC-2026-00042', 'IC'))

    def test_defaults_follow_the_last_checked_container(self):
        rows = [dict(status='Arrival checked', checked_at='2026-12-11 09:00', supplier_lot='A', expiry_date='2027-06-01',
                     received_on='2026-12-11', warehouse='Stores - VCL'),
                dict(status='Arrival checked', checked_at='2026-12-11 09:05', supplier_lot='B', expiry_date=None,
                     received_on='2026-12-11', warehouse='Stores - VCL'),
                dict(status='Expected', checked_at=None)]
        d = core.defaults(rows, '2026-12-12', 'Other')
        self.assertEqual((d['supplier_lot'], d['expiry_date'], d['warehouse']), ('B', '', 'Stores - VCL'))
        first = core.defaults([dict(status='Expected')], '2026-12-12', 'Stores - VCL')
        self.assertEqual(first, dict(supplier_lot='', expiry_date='', received_on='2026-12-12', warehouse='Stores - VCL'))

    def test_quantity_defaults_to_the_pack_and_typed_values_win(self):
        fb = dict(supplier_lot='L1', expiry_date='', received_on='2026-12-11', warehouse='Stores')
        a = core.arrival(dict(nominal_qty=20), dict(received_qty='', supplier_lot=' '), fb)
        self.assertEqual((a['received_qty'], a['supplier_lot'], a['warehouse']), (20, 'L1', 'Stores'))
        b = core.arrival(dict(nominal_qty=20), dict(received_qty='18.5', supplier_lot='L2 '), fb)
        self.assertEqual((b['received_qty'], b['supplier_lot']), ('18.5', 'L2'))

    def test_scan_state_refuses_wrong_order_receipted_replaced_and_repeats(self):
        base = dict(purchase_order='PO-1', status='Expected', purchase_receipt=None)
        self.assertIsNone(core.scan_state(base, 'PO-1'))
        self.assertIsNone(core.scan_state(dict(base, status='On hold'), 'PO-1'))
        self.assertEqual(core.scan_state(None, 'PO-1'), 'not_found')
        self.assertEqual(core.scan_state(base, 'PO-2'), 'other_po')
        self.assertEqual(core.scan_state(dict(base, purchase_receipt='PR-1'), 'PO-1'), 'on_receipt')
        self.assertEqual(core.scan_state(dict(base, status='Replaced'), 'PO-1'), 'replaced')
        self.assertEqual(core.scan_state(dict(base, status='Arrival checked'), 'PO-1'), 'already')

    def test_progress_counts(self):
        rows = [dict(status='Arrival checked'), dict(status='Arrival checked', purchase_receipt='PR'),
                dict(status='On hold'), dict(status='Expected'), dict(status='Replaced')]
        self.assertEqual(core.progress(rows), dict(total=4, arrived=2, on_hold=1, ready=1, on_receipt=1))


if __name__ == '__main__':
    unittest.main()
